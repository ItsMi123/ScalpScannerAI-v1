import pandas as pd
import pytest

from app.backtest.engine import BacktestConfig, aggregate, run_backtest
from app.core.models import Signal, SignalSide
from app.strategy import registry
from app.strategy.base import Strategy


class OneShot(Strategy):
    """Даёт один лонг-сигнал на свече signal_at, стоп/тейк заданы явно."""
    name = "one_shot"

    def __init__(self, signal_at=5, sl=95.0, tp=110.0):
        self.signal_at, self.sl, self.tp = signal_at, sl, tp

    def evaluate(self, symbol, timeframe, candles):
        if len(candles) - 1 != self.signal_at:
            return None
        return Signal(id="x", symbol=symbol, timeframe=timeframe, side=SignalSide.LONG, strategy=self.name,
                      entry=100.0, stop_loss=self.sl, take_profit=self.tp, confidence=1,
                      created_at=pd.Timestamp.now("UTC"), dedup_key="x")


@pytest.fixture
def one_shot(monkeypatch):
    info = registry.StrategyInfo("one_shot", "t", "t", OneShot)
    monkeypatch.setitem(registry.STRATEGIES, "one_shot", info)


def _df(bars):
    return pd.DataFrame([
        {"open_time": i * 3_600_000, "open": o, "high": h, "low": l, "close": c, "volume": 1.0}
        for i, (o, h, l, c) in enumerate(bars)
    ])


FLAT = [(100, 101, 99, 100)] * 6


def test_take_profit_hit_enters_next_open_and_pays_fees(one_shot):
    bars = FLAT + [(100, 101, 99, 100), (100, 111, 99.5, 110)]
    cfg = BacktestConfig(strategy="one_shot", fee_pct=0.1, slippage_pct=0.0, sizing="fixed", fixed_usd=1000)
    res = run_backtest(_df(bars), "T", "60", cfg)
    t = res["trades"][0]
    assert t["entry_time"] == 6 * 3_600_000  # открытие следующей свечи после сигнала
    assert t["reason"] == "take" and t["exit"] == pytest.approx(110)
    # 10 монет * +10 = 100$, комиссия (100+110)*10*0.001 = 2.1$
    assert t["pnl"] == pytest.approx(100 - 2.1)
    assert t["pnl_ideal"] == pytest.approx(100)
    assert res["metrics"]["winrate_pct"] == 100


def test_stop_wins_when_both_touched_in_same_bar(one_shot):
    bars = FLAT + [(100, 112, 94, 100)]
    cfg = BacktestConfig(strategy="one_shot", fee_pct=0, slippage_pct=0, sizing="fixed", fixed_usd=1000)
    t = run_backtest(_df(bars), "T", "60", cfg)["trades"][0]
    assert t["reason"] == "stop"
    assert t["pnl"] == pytest.approx(-50)


def test_gap_through_stop_skips_trade(one_shot):
    bars = FLAT + [(94, 96, 93, 95)]
    res = run_backtest(_df(bars), "T", "60", BacktestConfig(strategy="one_shot"))
    assert res["trades"] == [] and res["metrics"]["skipped"] == 1


def test_risk_sizing_loses_exactly_risk_on_stop(one_shot):
    bars = FLAT + [(100, 100, 94, 95)]
    cfg = BacktestConfig(strategy="one_shot", fee_pct=0, slippage_pct=0, sizing="risk",
                         risk_pct=1, initial_equity=1000, max_leverage=100)
    t = run_backtest(_df(bars), "T", "60", cfg)["trades"][0]
    assert t["pnl"] == pytest.approx(-10)  # 1% от 1000
    assert t["r_multiple"] == pytest.approx(-1)


def test_real_strategies_run_and_aggregate():
    import numpy as np
    rng = np.random.default_rng(0)
    n = 1500
    close = 100 * np.exp(np.cumsum(rng.normal(0.0002, 0.006, n)))
    open_ = np.r_[100, close[:-1]]
    df = pd.DataFrame({
        "open_time": np.arange(n) * 3_600_000, "open": open_,
        "high": np.maximum(open_, close) * 1.003, "low": np.minimum(open_, close) * 0.995,
        "close": close, "volume": 1.0,
    })
    results = []
    for name in registry.STRATEGIES:
        res = run_backtest(df, "T", "60", BacktestConfig(strategy=name))
        assert res["metrics"]["trades"] >= 0
        for t in res["trades"]:
            assert t["entry_time"] > t["signal_time"]
            assert t["exit_time"] >= t["entry_time"]
        results.append(res)
    agg = aggregate(results, 1000)
    assert agg["metrics"]["trades"] == sum(r["metrics"]["trades"] for r in results)
