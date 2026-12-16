"""Бэктест стратегий на исторических свечах.

Принципы (чтобы результат был честным, а не «красивым»):
- стратегия получает только закрытые свечи — то же окно, что и в живом сканере (window свечей);
- вход по рынку на ОТКРЫТИИ следующей свечи после сигнала, а не по цене закрытия сигнальной;
- комиссия берётся с входа и с выхода, проскальзывание ухудшает каждую цену исполнения;
- если внутри одной свечи задеты и стоп, и тейк — считаем, что сначала сработал стоп;
- если к моменту входа цена уже за стопом или за тейком — сделка пропускается
  (биржа такой ордер с SL/TP просто не примет);
- одна позиция на монету одновременно.
Отдельно считается результат «без комиссий и проскальзывания» — чтобы понять,
есть ли у стратегии преимущество само по себе.
"""
import math
from dataclasses import asdict, dataclass, field

import pandas as pd

from app.core.models import SignalSide
from app.strategy.registry import build_strategy, resolved_params


@dataclass
class BacktestConfig:
    strategy: str = "fakeout_ema"
    params: dict = field(default_factory=dict)
    fee_pct: float = 0.055        # комиссия за одну сторону, % (тейкер Bybit по базовому тарифу)
    slippage_pct: float = 0.02    # проскальзывание на каждое исполнение, %
    initial_equity: float = 1000.0
    sizing: str = "risk"          # "risk" — риск % депозита на сделку, "fixed" — фиксированная сумма
    risk_pct: float = 1.0
    fixed_usd: float = 300.0
    max_leverage: float = 5.0
    max_bars_in_trade: int = 0    # 0 — без ограничения по времени
    window: int = 300             # сколько последних свечей видит стратегия (как буфер живого сканера)


@dataclass
class Trade:
    symbol: str
    side: str
    signal_time: int
    entry_time: int
    entry: float
    stop_loss: float
    take_profit: float
    qty: float
    exit_time: int = 0
    exit: float = 0.0
    reason: str = ""
    pnl: float = 0.0            # с комиссиями и проскальзыванием, $
    pnl_ideal: float = 0.0      # без комиссий и проскальзывания, $
    fees: float = 0.0
    pnl_pct: float = 0.0        # от объёма позиции, %
    r_multiple: float = 0.0     # результат в единицах риска
    bars: int = 0


def _fill(price: float, side: str, is_entry: bool, slip: float) -> float:
    """Цена исполнения с проскальзыванием: всегда в худшую для нас сторону."""
    buying = (side == "long") == is_entry
    return float(price * (1 + slip) if buying else price * (1 - slip))


def run_backtest(df: pd.DataFrame, symbol: str, interval: str, cfg: BacktestConfig) -> dict:
    df = df.reset_index(drop=True)
    strategy = build_strategy(cfg.strategy, cfg.params)
    slip = cfg.slippage_pct / 100
    fee = cfg.fee_pct / 100

    equity = cfg.initial_equity
    equity_ideal = cfg.initial_equity
    curve = []
    trades: list[Trade] = []
    skipped = 0

    pending = None          # сигнал с прошлой свечи, ждёт входа на открытии текущей
    pos: Trade | None = None
    pos_ideal_entry = 0.0

    opens = df["open"].to_numpy(float)
    highs = df["high"].to_numpy(float)
    lows = df["low"].to_numpy(float)
    closes = df["close"].to_numpy(float)
    times = df["open_time"].to_numpy()

    if len(df):
        curve.append({"time": int(times[0]), "equity": equity, "equity_ideal": equity_ideal})

    def close_position(i: int, raw_price: float, reason: str) -> None:
        nonlocal pos, equity, equity_ideal
        assert pos is not None
        d = 1 if pos.side == "long" else -1
        exit_price = _fill(raw_price, pos.side, False, slip)
        gross = (exit_price - pos.entry) * pos.qty * d
        fees = (pos.entry + exit_price) * pos.qty * fee
        pos.exit_time = int(times[i])
        pos.exit = exit_price
        pos.reason = reason
        pos.fees = fees
        pos.pnl = float(gross - fees)
        pos.pnl_ideal = float((raw_price - pos_ideal_entry) * pos.qty * d)
        notional = pos.entry * pos.qty
        pos.pnl_pct = pos.pnl / notional * 100 if notional else 0.0
        risk = abs(pos.entry - pos.stop_loss) * pos.qty
        pos.r_multiple = pos.pnl / risk if risk else 0.0
        equity += pos.pnl
        equity_ideal += pos.pnl_ideal
        trades.append(pos)
        curve.append({"time": pos.exit_time, "equity": round(equity, 4), "equity_ideal": round(equity_ideal, 4)})
        pos = None

    for i in range(len(df)):
        # 1) вход по сигналу прошлой свечи
        if pending is not None and pos is None:
            sig = pending
            pending = None
            side = sig.side.value
            raw_open = float(opens[i])
            gap_bad = (raw_open <= sig.stop_loss or raw_open >= sig.take_profit) if side == "long" \
                else (raw_open >= sig.stop_loss or raw_open <= sig.take_profit)
            if gap_bad or equity <= 0:
                skipped += 1
            else:
                entry = _fill(raw_open, side, True, slip)
                stop_dist = abs(entry - sig.stop_loss)
                if cfg.sizing == "fixed":
                    notional = cfg.fixed_usd
                else:
                    notional = (equity * cfg.risk_pct / 100) / stop_dist * entry if stop_dist > 0 else 0
                notional = min(notional, equity * cfg.max_leverage)
                qty = notional / entry if entry > 0 else 0
                if qty <= 0:
                    skipped += 1
                else:
                    pos = Trade(
                        symbol=symbol, side=side, signal_time=int(times[i - 1]) if i else int(times[i]),
                        entry_time=int(times[i]), entry=entry, stop_loss=float(sig.stop_loss),
                        take_profit=float(sig.take_profit), qty=qty,
                    )
                    pos_ideal_entry = raw_open

        # 2) сопровождение позиции на этой свече
        if pos is not None:
            pos.bars += 1
            if pos.side == "long":
                hit_sl, hit_tp = lows[i] <= pos.stop_loss, highs[i] >= pos.take_profit
            else:
                hit_sl, hit_tp = highs[i] >= pos.stop_loss, lows[i] <= pos.take_profit
            if hit_sl:
                close_position(i, pos.stop_loss, "stop")
            elif hit_tp:
                close_position(i, pos.take_profit, "take")
            elif cfg.max_bars_in_trade and pos.bars >= cfg.max_bars_in_trade:
                close_position(i, float(closes[i]), "time")

        # 3) поиск нового сигнала по закрытой свече i
        if pos is None and pending is None:
            start = max(0, i - cfg.window + 1)
            window = df.iloc[start:i + 1]
            signal = strategy.evaluate(symbol, interval, window)
            if signal is not None:
                pending = signal

    if pos is not None:
        close_position(len(df) - 1, float(closes[-1]), "end")

    return {
        "symbol": symbol,
        "interval": interval,
        "strategy": cfg.strategy,
        "params": resolved_params(cfg.strategy, cfg.params),
        "config": asdict(cfg) | {"params": resolved_params(cfg.strategy, cfg.params)},
        "period": {
            "start": int(times[0]) if len(df) else None,
            "end": int(times[-1]) if len(df) else None,
            "bars": len(df),
        },
        "metrics": compute_metrics(trades, cfg.initial_equity, curve, skipped,
                                   buy_hold_pct=_buy_hold(df)),
        "equity_curve": curve,
        "trades": [asdict(t) for t in trades],
    }


def _buy_hold(df: pd.DataFrame) -> float | None:
    if len(df) < 2:
        return None
    return (float(df["close"].iloc[-1]) / float(df["open"].iloc[0]) - 1) * 100


def _max_drawdown(values: list[float]) -> float:
    peak, mdd = -math.inf, 0.0
    for v in values:
        peak = max(peak, v)
        if peak > 0:
            mdd = max(mdd, (peak - v) / peak * 100)
    return mdd


def compute_metrics(trades: list[Trade], initial: float, curve: list[dict], skipped: int,
                    buy_hold_pct: float | None = None) -> dict:
    n = len(trades)
    wins = [t for t in trades if t.pnl > 0]
    losses = [t for t in trades if t.pnl <= 0]
    gross_win = sum(t.pnl for t in wins)
    gross_loss = -sum(t.pnl for t in losses)
    total = sum(t.pnl for t in trades)
    total_ideal = sum(t.pnl_ideal for t in trades)
    ideal_wins = sum(t.pnl_ideal for t in trades if t.pnl_ideal > 0)
    ideal_losses = -sum(t.pnl_ideal for t in trades if t.pnl_ideal <= 0)

    def avg(xs):
        return sum(xs) / len(xs) if xs else 0.0

    return {
        "trades": n,
        "skipped": skipped,
        "wins": len(wins),
        "losses": len(losses),
        "winrate_pct": len(wins) / n * 100 if n else 0.0,
        "avg_win_pct": avg([t.pnl_pct for t in wins]),
        "avg_loss_pct": avg([t.pnl_pct for t in losses]),
        "profit_factor": (gross_win / gross_loss) if gross_loss > 0 else (math.inf if gross_win > 0 else 0.0),
        "expectancy_r": avg([t.r_multiple for t in trades]),
        "total_pnl": total,
        "total_return_pct": total / initial * 100 if initial else 0.0,
        "total_return_ideal_pct": total_ideal / initial * 100 if initial else 0.0,
        "profit_factor_ideal": (ideal_wins / ideal_losses) if ideal_losses > 0 else (math.inf if ideal_wins > 0 else 0.0),
        "fees_paid": sum(t.fees for t in trades),
        "max_drawdown_pct": _max_drawdown([p["equity"] for p in curve]),
        "avg_bars_in_trade": avg([t.bars for t in trades]),
        "buy_hold_pct": buy_hold_pct,
        "stops": sum(1 for t in trades if t.reason == "stop"),
        "takes": sum(1 for t in trades if t.reason == "take"),
    }


def aggregate(results: list[dict], initial: float) -> dict:
    """Сводка по нескольким монетам: каждая торговалась своим депозитом initial."""
    all_trades = [Trade(**t) for r in results for t in r["trades"]]
    all_trades.sort(key=lambda t: t.exit_time)
    total_initial = initial * len(results)
    eq = total_initial
    curve = [{"time": min((r["period"]["start"] or 0) for r in results) if results else 0,
              "equity": eq, "equity_ideal": eq}]
    eq_ideal = eq
    for t in all_trades:
        eq += t.pnl
        eq_ideal += t.pnl_ideal
        curve.append({"time": t.exit_time, "equity": round(eq, 4), "equity_ideal": round(eq_ideal, 4)})
    skipped = sum(r["metrics"]["skipped"] for r in results)
    bh = [r["metrics"]["buy_hold_pct"] for r in results if r["metrics"]["buy_hold_pct"] is not None]
    return {
        "metrics": compute_metrics(all_trades, total_initial, curve, skipped,
                                   buy_hold_pct=sum(bh) / len(bh) if bh else None),
        "equity_curve": curve,
    }


def json_safe(obj):
    """inf/nan -> None, чтобы результат сериализовался в JSON."""
    if isinstance(obj, float):
        return None if (math.isinf(obj) or math.isnan(obj)) else obj
    if isinstance(obj, dict):
        return {k: json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [json_safe(v) for v in obj]
    return obj


__all__ = ["BacktestConfig", "run_backtest", "aggregate", "json_safe", "SignalSide"]
