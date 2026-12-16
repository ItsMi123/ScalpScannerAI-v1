import asyncio
import logging
import math
from typing import List, Optional, Tuple

import httpx
import redis.asyncio as redis
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.crypto import decrypt, get_cipher
from app.core.db import async_session
from app.core.db_models import ExchangeCredentials, Subscription
from app.gateway.bybit_trading_client import BybitTradingClient

logger = logging.getLogger(__name__)

CONSUMER_GROUP = "execution-workers"


def round_down_to_step(value: float, step: float) -> float:
    """Округляет ВНИЗ до ближайшего кратного step — чтобы никогда не превысить лимит."""
    if step <= 0:
        return value
    steps = math.floor(value / step)
    result = steps * step
    # избавляемся от погрешностей float (например 0.1+0.2)
    decimals = len(str(step).split(".")[1]) if "." in str(step) else 0
    return round(result, decimals)


class ExecutionWorker:
    def __init__(self, settings: Settings, redis_client: redis.Redis):
        self._settings = settings
        self._redis = redis_client
        self._cipher = get_cipher(settings.encryption_key)
        self._public_client = httpx.AsyncClient(base_url=settings.bybit_rest_url, timeout=10.0)
        self._lot_size_cache: dict[str, Tuple[float, float]] = {}  # symbol -> (qty_step, min_qty)

    async def close(self) -> None:
        await self._public_client.aclose()

    async def _ensure_group(self) -> None:
        try:
            await self._redis.xgroup_create(
                self._settings.signals_stream, CONSUMER_GROUP, id="$", mkstream=True
            )
        except redis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def _get_lot_size(self, symbol: str) -> Tuple[float, float]:
        """Возвращает (qty_step, min_order_qty) для символа, с кэшированием."""
        if symbol in self._lot_size_cache:
            return self._lot_size_cache[symbol]

        resp = await self._public_client.get(
            "/v5/market/instruments-info",
            params={"category": "linear", "symbol": symbol},
        )
        resp.raise_for_status()
        data = resp.json()["result"]["list"][0]
        lot_filter = data["lotSizeFilter"]

        qty_step = float(lot_filter["qtyStep"])
        min_qty = float(lot_filter["minOrderQty"])

        self._lot_size_cache[symbol] = (qty_step, min_qty)
        return qty_step, min_qty

    async def run(self) -> None:
        await self._ensure_group()
        logger.info(
            "Execution worker запущен (DRY_RUN=%s), стрим: %s",
            self._settings.dry_run, self._settings.signals_stream,
        )

        while True:
            response = await self._redis.xreadgroup(
                CONSUMER_GROUP,
                "worker-1",
                {self._settings.signals_stream: ">"},
                count=10,
                block=5000,
            )
            if not response:
                continue

            for stream_key, messages in response:
                for message_id, fields in messages:
                    try:
                        await self._handle_signal(fields)
                    except Exception:
                        logger.exception("Ошибка исполнения по сообщению %s", message_id)
                    finally:
                        await self._redis.xack(stream_key, CONSUMER_GROUP, message_id)

    async def _handle_signal(self, fields: dict) -> None:
        symbol = fields["symbol"]
        strategy = fields["strategy"]
        confidence = float(fields["confidence"])

        subs = await self._matching_auto_trade_subscriptions(symbol, strategy, confidence)
        for sub in subs:
            await self._execute_for_subscription(sub, fields)

    async def _matching_auto_trade_subscriptions(
        self, symbol: str, strategy: str, confidence: float
    ) -> List[Subscription]:
        async with async_session() as session:
            result = await session.execute(
                select(Subscription).where(
                    Subscription.is_active.is_(True),
                    Subscription.delivery_channel == "auto_trade",
                )
            )
            all_subs = result.scalars().all()

        matched = []
        for sub in all_subs:
            if sub.symbols and symbol not in sub.symbols:
                continue
            if sub.strategies and strategy not in sub.strategies:
                continue
            if confidence < sub.min_confidence:
                continue
            matched.append(sub)
        return matched

    async def _get_credentials(self, user_id) -> Optional[ExchangeCredentials]:
        async with async_session() as session:
            result = await session.execute(
                select(ExchangeCredentials).where(
                    ExchangeCredentials.user_id == user_id,
                    ExchangeCredentials.exchange == "bybit",
                )
            )
            return result.scalars().first()

    async def _execute_for_subscription(self, sub: Subscription, fields: dict) -> None:
        creds = await self._get_credentials(sub.user_id)
        if creds is None:
            logger.warning("У пользователя %s нет ключей Bybit - пропускаем", sub.user_id)
            return

        api_key = decrypt(self._cipher, creds.encrypted_api_key)
        api_secret = decrypt(self._cipher, creds.encrypted_api_secret)

        symbol = fields["symbol"]
        entry = float(fields["entry"])
        stop_loss = float(fields["stop_loss"])
        take_profit = float(fields["take_profit"])
        side = "Buy" if fields["side"] == "long" else "Sell"

        raw_qty = sub.max_position_usd / entry
        qty_step, min_qty = await self._get_lot_size(symbol)
        qty = round_down_to_step(raw_qty, qty_step)

        if qty < min_qty:
            logger.warning(
                "Позиция слишком маленькая для %s: qty=%s < min_qty=%s "
                "(увеличьте max_position_usd для подписки %s)",
                symbol, qty, min_qty, sub.id,
            )
            return

        if self._settings.dry_run:
            logger.info(
                "[DRY_RUN] Ордер НЕ отправлен: %s %s qty=%s entry=%s SL=%s TP=%s (user=%s)",
                symbol, side, qty, entry, stop_loss, take_profit, sub.user_id,
            )
            return

        client = BybitTradingClient(api_key, api_secret)
        try:
            result = await client.place_market_order(
                symbol=symbol,
                side=side,
                qty=qty,
                stop_loss=stop_loss,
                take_profit=take_profit,
            )
            logger.info("Ордер размещён: %s (user=%s)", result, sub.user_id)
        except Exception:
            logger.exception("Не удалось разместить ордер для пользователя %s", sub.user_id)
        finally:
            await client.close()


async def run() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    redis_client = redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_timeout=10,
        socket_connect_timeout=10,
        health_check_interval=30,
    )

    worker = ExecutionWorker(settings, redis_client)
    try:
        await worker.run()
    finally:
        await worker.close()
        await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(run())
    