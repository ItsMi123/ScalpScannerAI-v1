from collections import deque

import pandas as pd

from app.core.models import Candle


class CandleBuffer:
    def __init__(self, maxlen: int = 300):
        self._candles: deque[Candle] = deque(maxlen=maxlen)

    def add(self, candle: Candle) -> None:
        self._candles.append(candle)

    def ready(self, minimum: int) -> bool:
        return len(self._candles) >= minimum

    def latest(self) -> Candle | None:
        if not self._candles:
            return None
        return self._candles[-1]

    def candles(self) -> list[Candle]:
        return list(self._candles)

    def to_dataframe(self) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "open_time": c.open_time,
                    "open": c.open,
                    "high": c.high,
                    "low": c.low,
                    "close": c.close,
                    "volume": c.volume,
                }
                for c in self._candles
            ]
        )

    def __len__(self):
        return len(self._candles)
    