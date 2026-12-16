import hashlib
from datetime import datetime, timezone
from typing import Optional

import pandas as pd

from app.core.models import Signal, SignalSide
from app.scanner.indicators import calculate_ema
from app.strategy.base import Strategy


class FakeoutEmaStrategy(Strategy):
    name = "fakeout_ema"

    def __init__(
        self,
        fast_period: int = 21,
        slow_period: int = 100,
        wick_threshold: float = 0.998,
        take_profit_pct: float = 1.012,
        stop_loss_buffer: float = 0.998,
    ):
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.wick_threshold = wick_threshold
        self.take_profit_pct = take_profit_pct
        self.stop_loss_buffer = stop_loss_buffer

    def evaluate(self, symbol: str, timeframe: str, candles: pd.DataFrame) -> Optional[Signal]:
        if len(candles) < self.slow_period + 1:
            return None

        df = candles.copy()
        df["ema_fast"] = calculate_ema(df, self.fast_period)
        df["ema_slow"] = calculate_ema(df, self.slow_period)

        last = df.iloc[-1]

        close = float(last["close"])
        low = float(last["low"])
        ema_fast = float(last["ema_fast"])
        ema_slow = float(last["ema_slow"])

        if pd.isna(ema_fast) or pd.isna(ema_slow):
            return None

        if ema_fast <= ema_slow:
            return None
        if low > ema_slow * self.wick_threshold:
            return None
        if close <= ema_slow:
            return None

        entry = close
        stop_loss = round(low * self.stop_loss_buffer, 6)
        take_profit = round(entry * self.take_profit_pct, 6)

        open_time = last["open_time"]
        dedup_key = f"{symbol}:{timeframe}:{self.name}:{open_time}"

        return Signal(
            id=hashlib.sha1(dedup_key.encode()).hexdigest()[:16],
            symbol=symbol,
            timeframe=timeframe,
            side=SignalSide.LONG,
            strategy=self.name,
            entry=entry,
            stop_loss=stop_loss,
            take_profit=take_profit,
            confidence=0.6,
            created_at=datetime.now(timezone.utc),
            dedup_key=dedup_key,
        )
