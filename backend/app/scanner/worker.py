import asyncio
import logging
from datetime import datetime, timezone

import redis.asyncio as redis

from app.core.config import Settings, get_settings
from app.core.models import Candle
from app.scanner.candle_buffer import CandleBuffer
from app.strategy.base import Strategy
from app.strategy.ema_crossover import EmaCrossoverStrategy

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Дедупликация: не шлём один и тот же сигнал повторно в течение окна
_SEEN_TTL_SECONDS = 60 * 60


class ScannerWorker:
    def __init__(
        self,
        settings: Settings,
        redis_client: redis.Redis,
        symbols: list[str],
        strategies: list[Strategy],
    ):
        self._settings = settings
        self._redis = redis_client
        self._symbols = symbols
        self._strategies = strategies
        self._buffer = CandleBuffer()

    def _stream_key(self, symbol: str) -> str:
        return f"{self._settings.market_data_stream_prefix}.{symbol}"

    async def _already_sent(self, dedup_key: str) -> bool:
        # SET NX с TTL — атомарная проверка-и-установка, безопасно при нескольких воркерах
        was_set = await self._redis.set(
            f"seen:{dedup_key}", "1", nx=True, ex=_SEEN_TTL_SECONDS
        )
        return not was_set

    async def _handle_candle(self, candle: Candle) -> None:
        self._buffer.add(candle)
        df = self._buffer.as_dataframe(candle.symbol)

        for strategy in self._strategies:
            if not self._buffer.is_ready(candle.symbol, strategy.min_candles_required()):
                continue

            signal = strategy.evaluate(candle.symbol, candle.timeframe, df)
            if signal is None:
                continue

            if await self._already_sent(signal.dedup_key):
                logger.debug("Дубликат сигнала пропущен: %s", signal.dedup_key)
                continue

            await self._redis.xadd(
                self._settings.signals_stream,
                {
                    "id": signal.id,
                    "symbol": signal.symbol,
                    "side": signal.side.value,
                    "strategy": signal.strategy,
                    "entry": signal.entry,
                    "stop_loss": signal.stop_loss,
                    "take_profit": signal.take_profit,
                    "confidence": signal.confidence,
                    "created_at": signal.created_at.isoformat(),
                },
                maxlen=10000,
                approximate=True,
            )
            logger.info("Новый сигнал: %s %s %s @ %.4f", signal.symbol, signal.side.value, signal.strategy, signal.entry)

    async def run(self) -> None:
        streams = {self._stream_key(s): "$" for s in self._symbols}
        logger.info("Scanner слушает потоки: %s", list(streams.keys()))

        while True:
            results = await self._redis.xread(streams, block=5000, count=50)
            for stream_key, messages in results or []:
                for _msg_id, fields in messages:
                    candle = Candle(
                        symbol=fields["symbol"],
                        timeframe=fields["timeframe"],
                        open_time=datetime.fromisoformat(fields["open_time"]),
                        open=float(fields["open"]),
                        high=float(fields["high"]),
                        low=float(fields["low"]),
                        close=float(fields["close"]),
                        volume=float(fields["volume"]),
                    )
                    await self._handle_candle(candle)
                    # обновляем позицию чтения на "последнее сообщение"
                    streams[stream_key] = _msg_id


async def run() -> None:
    settings = get_settings()
    redis_client = redis.from_url(settings.redis_url, decode_responses=True)
    worker = ScannerWorker(
        settings,
        redis_client,
        symbols=settings.symbols,
        strategies=[EmaCrossoverStrategy()],
    )
    await worker.run()


if __name__ == "__main__":
    asyncio.run(run())
