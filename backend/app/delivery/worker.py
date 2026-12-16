import asyncio
import logging
from typing import List

import redis.asyncio as redis
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.db import async_session
from app.core.db_models import Subscription
from app.delivery.telegram_sender import TelegramSender

logger = logging.getLogger(__name__)

CONSUMER_GROUP = "delivery-workers"


class DeliveryWorker:
    def __init__(self, settings: Settings, redis_client: redis.Redis, telegram: TelegramSender):
        self._settings = settings
        self._redis = redis_client
        self._telegram = telegram

    async def _ensure_group(self) -> None:
        try:
            await self._redis.xgroup_create(
                self._settings.signals_stream, CONSUMER_GROUP, id="$", mkstream=True
            )
        except redis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def _all_telegram_subscriptions(self) -> List[Subscription]:
        async with async_session() as session:
            result = await session.execute(
                select(Subscription).where(
                    Subscription.is_active.is_(True),
                    Subscription.delivery_channel == "telegram",
                )
            )
            return list(result.scalars().all())

    async def notify_startup(self) -> None:
        subs = await self._all_telegram_subscriptions()
        for sub in subs:
            if sub.telegram_chat_id:
                await self._telegram.send(sub.telegram_chat_id, "Delivery Gateway запущен.")

    async def run(self) -> None:
        await self._ensure_group()
        await self.notify_startup()
        logger.info("Delivery worker запущен, стрим: %s", self._settings.signals_stream)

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
                        await self._deliver(fields)
                    except Exception:
                        logger.exception("Ошибка доставки сообщения %s", message_id)
                    finally:
                        await self._redis.xack(stream_key, CONSUMER_GROUP, message_id)

    async def _deliver(self, fields: dict) -> None:
        symbol = fields["symbol"]
        strategy = fields["strategy"]
        confidence = float(fields["confidence"])

        subscriptions = await self._matching_subscriptions(symbol, strategy, confidence)
        if not subscriptions:
            logger.debug("Нет подписчиков для %s/%s", symbol, strategy)
            return

        text = self._format_message(fields)

        for sub in subscriptions:
            if sub.delivery_channel == "telegram" and sub.telegram_chat_id:
                await self._telegram.send(sub.telegram_chat_id, text)
            else:
                logger.debug("Канал %s пока не поддержан", sub.delivery_channel)

    async def _matching_subscriptions(
        self, symbol: str, strategy: str, confidence: float
    ) -> List[Subscription]:
        async with async_session() as session:
            result = await session.execute(
                select(Subscription).where(Subscription.is_active.is_(True))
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

    @staticmethod
    def _format_message(fields: dict) -> str:
        return (
            f"Сигнал: {fields['symbol']}\n"
            f"Направление: {fields['side'].upper()}\n"
            f"Стратегия: {fields['strategy']}\n"
            f"Entry: {fields['entry']}\n"
            f"SL: {fields['stop_loss']}\n"
            f"TP: {fields['take_profit']}\n"
            f"Confidence: {fields['confidence']}"
        )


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
    telegram = TelegramSender(settings.tg_bot_token)

    worker = DeliveryWorker(settings, redis_client, telegram)
    try:
        await worker.run()
    finally:
        await telegram.close()
        await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(run())
