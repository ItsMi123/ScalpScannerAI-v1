import logging
from typing import Dict, List, Tuple

from app.core.models import Candle, Signal
from app.scanner.candle_buffer import CandleBuffer
from app.strategy.base import Strategy

logger = logging.getLogger(__name__)


class ScannerEngine:
    def __init__(self, strategies: List[Strategy], buffer_size: int = 300):
        self._strategies = strategies
        self._buffer_size = buffer_size
        self._buffers: Dict[Tuple[str, str], CandleBuffer] = {}

    def _buffer_for(self, symbol: str, timeframe: str) -> CandleBuffer:
        key = (symbol, timeframe)
        if key not in self._buffers:
            self._buffers[key] = CandleBuffer(maxlen=self._buffer_size)
        return self._buffers[key]

    def process_candle(self, candle: Candle) -> List[Signal]:
        buffer = self._buffer_for(candle.symbol, candle.timeframe)
        buffer.add(candle)
        df = buffer.to_dataframe()

        signals: List[Signal] = []
        for strategy in self._strategies:
            try:
                signal = strategy.evaluate(candle.symbol, candle.timeframe, df)
            except Exception:
                logger.exception("Ошибка в стратегии %s для %s", strategy.name, candle.symbol)
                continue
            if signal is not None:
                signals.append(signal)

        return signals
