from abc import ABC, abstractmethod

import pandas as pd

from app.core.models import Signal


class Strategy(ABC):
    """Общий интерфейс: любая стратегия принимает df свечей и либо
    возвращает Signal, либо None (нет сетапа на этом баре)."""

    name: str

    @abstractmethod
    def min_candles_required(self) -> int: ...

    @abstractmethod
    def evaluate(self, symbol: str, timeframe: str, df: pd.DataFrame) -> Signal | None: ...
