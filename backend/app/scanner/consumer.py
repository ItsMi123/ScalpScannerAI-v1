import asyncio
import logging

import redis.asyncio as redis

from app.core.config import Settings, get_settings
from app.core.models import Candle, Signal
from app.risk.manager import RiskManager
from app.scanner.engine import ScannerEngine

logger = logging.getLogger(__name__)

CONSUMER_GROUP = "scanner-workers"


class ScannerConsumer:
    def __init__(
        self,
        settings: Settings,
        redis_client: redis.Redis,
        engine: ScannerEngine,
        risk_manager: RiskManager,
        consumer_name: str = "worker-1",
    ):
        self._settings = settings
        self._redis = redis_client
        self._engine = engine
        self._risk = risk_manager
        self._consumer_name = consumer_name

    def _stream_key(self, symbol: str) -> str:
        return f"{self._settings.market_data_stream_prefix}.{symbol}"

    async def _ensure_groups(self) -> None:
        for symbol in self._settings.symbols:
            key = self._stream_key(symbol)
            try:
                await self._redis.xgroup_create(key, CONSUMER_GROUP, id="$", mkstream=True)
            except redis.ResponseError as exc:
                if "BUSYGROUP" not in str(exc):
                    raise

    async def run(self) -> None:
        await self._ensure_groups()
        streams = {self._stream_key(s): ">" for s in self._settings.symbols}

        logger.info("Scanner consumer ???????, ??????: %s", list(streams.keys()))

        while True:
            response = await self._redis.xreadgroup(
                CONSUMER_GROUP, self._consumer_name, streams, count=10, block=5000
            )
            if not response:
                continue

            for stream_key, messages in response:
                for message_id, fields in messages:
                    try:
                        candle = self._parse_candle(fields)
                        signals = self._engine.process_candle(candle)
                        for signal in signals:
                            await self._publish_signal(signal)
                    except Exception:
                        logger.exception("?????? ????????? ????????? %s", message_id)
                    finally:
                        await self._redis.xack(stream_key, CONSUMER_GROUP, message_id)

    @staticmethod
    def _parse_candle(fields: dict) -> Candle:
        return Candle(
            symbol=fields["symbol"],
            timeframe=fields["timeframe"],
            open_time=fields["open_time"],
            open=float(fields["open"]),
            high=float(fields["high"]),
            low=float(fields["low"]),
            close=float(fields["close"]),
            volume=float(fields["volume"]),
        )

    async def _publish_signal(self, signal: Signal) -> None:
        if not await self._risk.check(signal.symbol):
            return

        was_set = await self._redis.set(f"dedup:{signal.dedup_key}", "1", nx=True, ex=3600)
        if not was_set:
            logger.debug("?????? %s ??? ????????????, ??????????", signal.dedup_key)
            return

        await self._redis.xadd(
            self._settings.signals_stream,
            {
                "id": signal.id,
                "symbol": signal.symbol,
                "timeframe": signal.timeframe,
                "side": signal.side.value,
                "strategy": signal.strategy,
                "entry": signal.entry,
                "stop_loss": signal.stop_loss,
                "take_profit": signal.take_profit,
                "confidence": signal.confidence,
                "created_at": signal.created_at.isoformat(),
                "dedup_key": signal.dedup_key,
            },
        )
        logger.info(
            "??????: %s %s %s @ %s (SL %s / TP %s)",
            signal.symbol, signal.side.value, signal.strategy, signal.entry,
            signal.stop_loss, signal.take_profit,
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

    from app.strategy.ema_crossover import EmaCrossoverStrategy
    from app.strategy.fakeout_ema import FakeoutEmaStrategy

    engine = ScannerEngine(strategies=[FakeoutEmaStrategy(), EmaCrossoverStrategy()])
    risk_manager = RiskManager(redis_client, max_signals_per_symbol_per_hour=3)
    consumer = ScannerConsumer(settings, redis_client, engine, risk_manager)

    try:
        await consumer.run()
    finally:
        await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(run())
