from abc import ABC, abstractmethod
from typing import Optional

import pandas as pd

from app.core.models import Signal


class Strategy(ABC):
    """
    Базовый интерфейс стратегии.

    evaluate() ничего не знает о Redis/Bybit и работает с готовым
    DataFrame свечей. Поэтому один и тот же класс стратегии
    используется и в живом Scanner Engine, и в бэктесте.
    """

    name: str

    @abstractmethod
    def evaluate(self, symbol: str, timeframe: str, candles: pd.DataFrame) -> Optional[Signal]:
        """
        candles — DataFrame с колонками open_time, open, high, low, close, volume,
        отсортированный по времени (старые -> новые). Последняя строка — последняя
        закрытая свеча.
        """
        ...
