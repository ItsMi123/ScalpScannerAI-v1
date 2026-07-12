import logging

import redis.asyncio as redis

from app.core.config import Settings
from app.core.models import Candle

logger = logging.getLogger(__name__)


class MarketDataPublisher:
    """Пишет свечи в Redis Stream. Scanner-воркеры читают оттуда независимо от gateway."""

    def __init__(self, settings: Settings, redis_client: redis.Redis):
        self._settings = settings
        self._redis = redis_client

    def _stream_key(self, symbol: str) -> str:
        return f"{self._settings.market_data_stream_prefix}.{symbol}"

    async def publish(self, candle: Candle) -> None:
        await self._redis.xadd(
            self._stream_key(candle.symbol),
            {
                "symbol": candle.symbol,
                "timeframe": candle.timeframe,
                "open_time": candle.open_time.isoformat(),
                "open": candle.open,
                "high": candle.high,
                "low": candle.low,
                "close": candle.close,
                "volume": candle.volume,
            },
            maxlen=5000,  # держим стрим ограниченным, не растим бесконечно
            approximate=True,
        )
        logger.debug("Опубликована свеча %s %s", candle.symbol, candle.open_time)
