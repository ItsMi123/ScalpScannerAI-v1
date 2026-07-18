import pandas as pd

from app.scanner.indicators import calculate_ema
from app.strategy.fakeout_ema import FakeoutEmaStrategy


def _make_uptrend(n: int) -> pd.DataFrame:
    rows = []
    price = 100.0
    for i in range(n):
        price += 0.5
        rows.append({
            "open_time": i,
            "open": price - 0.3,
            "high": price + 0.3,
            "low": price - 0.3,
            "close": price,
            "volume": 10.0,
        })
    return pd.DataFrame(rows)


def _make_uptrend_with_fakeout(n_slow: int = 100) -> pd.DataFrame:
    df = _make_uptrend(n_slow + 5)
    ema_slow_last = calculate_ema(df, 100).iloc[-1]
    df.loc[df.index[-1], "low"] = ema_slow_last * 0.99
    return df


def test_fakeout_triggers_on_wick_rejection():
    strategy = FakeoutEmaStrategy(fast_period=21, slow_period=100)
    df = _make_uptrend_with_fakeout()

    signal = strategy.evaluate("BTCUSDT", "5", df)

    assert signal is not None
    assert signal.symbol == "BTCUSDT"
    assert signal.strategy == "fakeout_ema"
    assert signal.stop_loss < signal.entry < signal.take_profit


def test_no_signal_with_insufficient_history():
    strategy = FakeoutEmaStrategy(fast_period=21, slow_period=100)
    df = _make_uptrend(10)

    signal = strategy.evaluate("BTCUSDT", "5", df)

    assert signal is None


def test_no_signal_without_wick_rejection():
    strategy = FakeoutEmaStrategy(fast_period=21, slow_period=100)
    df = _make_uptrend(105)

    signal = strategy.evaluate("BTCUSDT", "5", df)

    assert signal is None
