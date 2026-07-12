import asyncio
import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime, timezone

import httpx
import websockets

from app.core.config import Settings
from app.core.models import Candle

logger = logging.getLogger(__name__)


class BybitClient:
    """Единая точка входа к Bybit: одно REST-соединение + одно WS на все символы.

    Важно: это НЕ клиент на пользователя. Он общий для всего сервиса —
    рыночные данные одинаковы для всех подписчиков, поэтому не нужно
    открывать отдельное соединение на каждого юзера.
    """

    def __init__(self, settings: Settings):
        self._settings = settings
        self._http = httpx.AsyncClient(base_url=settings.bybit_rest_url, timeout=10.0)

    async def close(self) -> None:
        await self._http.aclose()

    async def get_klines(
        self, symbol: str, interval: str, limit: int = 200
    ) -> list[Candle]:
        """Исторические свечи через REST (используется для warm-up индикаторов)."""
        resp = await self._http.get(
            "/v5/market/kline",
            params={
                "category": "linear",
                "symbol": symbol,
                "interval": interval,
                "limit": limit,
            },
        )
        resp.raise_for_status()
        rows = resp.json()["result"]["list"]
        candles = [
            Candle(
                symbol=symbol,
                timeframe=interval,
                open_time=datetime.fromtimestamp(int(r[0]) / 1000, tz=timezone.utc),
                open=float(r[1]),
                high=float(r[2]),
                low=float(r[3]),
                close=float(r[4]),
                volume=float(r[5]),
            )
            for r in rows
        ]
        return list(reversed(candles))  # Bybit отдаёт от новых к старым

    async def stream_klines(
        self, symbols: list[str], interval: str
    ) -> AsyncIterator[Candle]:
        """Живой поток закрытых свечей по нескольким символам через одно WS-соединение."""
        args = [f"kline.{interval}.{s}" for s in symbols]
        backoff = 1

        while True:
            try:
                async with websockets.connect(
                    self._settings.bybit_ws_public_url, ping_interval=20
                ) as ws:
                    await ws.send(json.dumps({"op": "subscribe", "args": args}))
                    backoff = 1
                    async for raw in ws:
                        msg = json.loads(raw)
                        candle = self._parse_kline_message(msg)
                        if candle is not None:
                            yield candle
            except (websockets.ConnectionClosed, OSError) as exc:
                logger.warning("Bybit WS отключился: %s, переподключение через %ss", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)

    @staticmethod
    def _parse_kline_message(msg: dict) -> Candle | None:
        topic = msg.get("topic", "")
        if not topic.startswith("kline."):
            return None
        data = msg.get("data") or []
        if not data:
            return None
        k = data[0]
        if not k.get("confirm"):  # берём только закрытые свечи
            return None
        _, interval, symbol = topic.split(".", 2)
        return Candle(
            symbol=symbol,
            timeframe=interval,
            open_time=datetime.fromtimestamp(int(k["start"]) / 1000, tz=timezone.utc),
            open=float(k["open"]),
            high=float(k["high"]),
            low=float(k["low"]),
            close=float(k["close"]),
            volume=float(k["volume"]),
        )
