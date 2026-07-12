from datetime import datetime
from enum import Enum

from pydantic import BaseModel


class Candle(BaseModel):
    symbol: str
    timeframe: str
    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


class SignalSide(str, Enum):
    LONG = "long"
    SHORT = "short"


class Signal(BaseModel):
    id: str
    symbol: str
    timeframe: str
    side: SignalSide
    strategy: str
    entry: float
    stop_loss: float
    take_profit: float
    confidence: float
    created_at: datetime
    # для дедупликации одинаковых сигналов в скользящем окне
    dedup_key: str
