import asyncio
import logging

import redis.asyncio as redis

from app.core.config import get_settings
from app.gateway.bybit_client import BybitClient
from app.gateway.publisher import MarketDataPublisher

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def run() -> None:
    settings = get_settings()
    redis_client = redis.from_url(settings.redis_url, decode_responses=True)
    client = BybitClient(settings)
    publisher = MarketDataPublisher(settings, redis_client)

    logger.info("Запуск ingest для символов: %s", settings.symbols)
    try:
        async for candle in client.stream_klines(
            settings.symbols, str(settings.timeframe_minutes)
        ):
            await publisher.publish(candle)
    finally:
        await client.close()
        await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(run())
