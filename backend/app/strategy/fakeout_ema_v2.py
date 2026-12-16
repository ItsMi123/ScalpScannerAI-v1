import hashlib
from datetime import datetime, timezone
from typing import Optional

import pandas as pd

from app.core.models import Signal, SignalSide
from app.scanner.indicators import calculate_ema
from app.strategy.base import Strategy


class FakeoutEmaV2Strategy(Strategy):
    """Ложный пробой EMA, версия 2.

    Отличия от fakeout_ema:
    - тейк считается от размера стопа (R:R), а не фиксированным процентом —
      прибыль на сделке всегда в rr раз больше риска;
    - сигналы со слишком длинной тенью (стоп дальше max_stop_pct %) пропускаются;
    - сигналы со слишком коротким стопом (меньше min_stop_pct %) тоже пропускаются —
      там комиссии съедают большую часть риска;
    - медленная EMA должна расти (наклон за slope_bars свечей), а не просто быть ниже быстрой.
    """

    name = "fakeout_ema_v2"

    def __init__(
        self,
        fast_period: int = 21,
        slow_period: int = 100,
        wick_threshold: float = 0.998,
        stop_loss_buffer: float = 0.998,
        rr: float = 2.0,
        max_stop_pct: float = 2.0,
        min_stop_pct: float = 0.3,
        slope_bars: int = 10,
    ):
        self.fast_period = int(fast_period)
        self.slow_period = int(slow_period)
        self.wick_threshold = float(wick_threshold)
        self.stop_loss_buffer = float(stop_loss_buffer)
        self.rr = float(rr)
        self.max_stop_pct = float(max_stop_pct)
        self.min_stop_pct = float(min_stop_pct)
        self.slope_bars = int(slope_bars)

    def evaluate(self, symbol: str, timeframe: str, candles: pd.DataFrame) -> Optional[Signal]:
        if len(candles) < self.slow_period + self.slope_bars + 1:
            return None

        ema_fast_s = calculate_ema(candles, self.fast_period)
        ema_slow_s = calculate_ema(candles, self.slow_period)

        last = candles.iloc[-1]
        close = float(last["close"])
        low = float(last["low"])
        ema_fast = float(ema_fast_s.iloc[-1])
        ema_slow = float(ema_slow_s.iloc[-1])
        ema_slow_prev = float(ema_slow_s.iloc[-1 - self.slope_bars])

        if pd.isna(ema_fast) or pd.isna(ema_slow):
            return None
        if ema_fast <= ema_slow or ema_slow <= ema_slow_prev:
            return None
        if low > ema_slow * self.wick_threshold:
            return None
        if close <= ema_slow:
            return None

        entry = close
        stop_loss = low * self.stop_loss_buffer
        stop_pct = (entry - stop_loss) / entry * 100
        if stop_pct > self.max_stop_pct or stop_pct < self.min_stop_pct:
            return None

        take_profit = entry + (entry - stop_loss) * self.rr

        open_time = last["open_time"]
        dedup_key = f"{symbol}:{timeframe}:{self.name}:{open_time}"

        return Signal(
            id=hashlib.sha1(dedup_key.encode()).hexdigest()[:16],
            symbol=symbol,
            timeframe=timeframe,
            side=SignalSide.LONG,
            strategy=self.name,
            entry=entry,
            stop_loss=round(stop_loss, 8),
            take_profit=round(take_profit, 8),
            confidence=0.6,
            created_at=datetime.now(timezone.utc),
            dedup_key=dedup_key,
        )
