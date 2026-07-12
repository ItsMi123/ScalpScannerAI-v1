import hashlib
from datetime import datetime, timezone

import pandas as pd

from app.core.models import Signal, SignalSide
from app.risk.position_sizing import calc_stop_and_target
from app.scanner.indicators import adx, atr, ema
from app.strategy.base import Strategy


class EmaCrossoverStrategy(Strategy):
    name = "ema_crossover"

    def __init__(self, fast: int = 9, slow: int = 21, min_adx: float = 20.0):
        self.fast = fast
        self.slow = slow
        self.min_adx = min_adx

    def min_candles_required(self) -> int:
        return self.slow + 20  # запас на прогрев EMA/ADX

    def evaluate(self, symbol: str, timeframe: str, df: pd.DataFrame) -> Signal | None:
        if len(df) < self.min_candles_required():
            return None

        close = df["close"]
        ema_fast = ema(close, self.fast)
        ema_slow = ema(close, self.slow)
        adx_val = adx(df).iloc[-1]
        atr_val = atr(df).iloc[-1]

        if adx_val < self.min_adx:
            return None  # фильтр силы тренда — без него много ложных сигналов во флэте

        crossed_up = ema_fast.iloc[-2] <= ema_slow.iloc[-2] and ema_fast.iloc[-1] > ema_slow.iloc[-1]
        crossed_down = ema_fast.iloc[-2] >= ema_slow.iloc[-2] and ema_fast.iloc[-1] < ema_slow.iloc[-1]

        if not (crossed_up or crossed_down):
            return None

        side = SignalSide.LONG if crossed_up else SignalSide.SHORT
        entry = float(close.iloc[-1])
        sl, tp = calc_stop_and_target(entry, float(atr_val), side)

        bar_time = df["open_time"].iloc[-1]
        dedup_key = f"{symbol}:{timeframe}:{self.name}:{side.value}:{bar_time}"

        return Signal(
            id=hashlib.sha1(dedup_key.encode()).hexdigest()[:16],
            symbol=symbol,
            timeframe=timeframe,
            side=side,
            strategy=self.name,
            entry=entry,
            stop_loss=sl,
            take_profit=tp,
            confidence=min(float(adx_val) / 50, 1.0),
            created_at=datetime.now(timezone.utc),
            dedup_key=dedup_key,
        )
