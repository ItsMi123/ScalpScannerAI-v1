from collections import deque

import pandas as pd

from app.core.models import Candle


class CandleBuffer:
    """Держит последние N свечей на символ в памяти конкретного scanner-воркера.

    При шардировании по символам каждый воркер отвечает только за свой
    поднабор символов, так что буфер не растёт неограниченно.
    """

    def __init__(self, max_len: int = 300):
        self._max_len = max_len
        self._data: dict[str, deque[Candle]] = {}

    def add(self, candle: Candle) -> None:
        buf = self._data.setdefault(candle.symbol, deque(maxlen=self._max_len))
        buf.append(candle)

    def is_ready(self, symbol: str, min_len: int) -> bool:
        return len(self._data.get(symbol, ())) >= min_len

    def as_dataframe(self, symbol: str) -> pd.DataFrame:
        rows = self._data.get(symbol, ())
        return pd.DataFrame(
            {
                "open_time": [c.open_time for c in rows],
                "open": [c.open for c in rows],
                "high": [c.high for c in rows],
                "low": [c.low for c in rows],
                "close": [c.close for c in rows],
                "volume": [c.volume for c in rows],
            }
        )
