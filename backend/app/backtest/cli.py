"""Бэктест из командной строки.

Примеры (из папки backend):
    python -m app.backtest.cli --symbols BTCUSDT,ETHUSDT,SOLUSDT --interval 60 --days 365 --strategy fakeout_ema
    python -m app.backtest.cli --symbols BTCUSDT --strategy fakeout_ema_v2 --param rr=2.5 --param max_stop_pct=1.5
"""
import argparse
import asyncio
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from app.backtest.engine import BacktestConfig, aggregate, run_backtest
from app.core.config import get_settings
from app.market.bybit_public import BybitPublic
from app.strategy.registry import STRATEGIES

OUT_DIR = Path(__file__).resolve().parents[2] / "data" / "backtests"


def _fmt(v, suffix="", digits=2):
    if v is None:
        return "—"
    if isinstance(v, float):
        if v == float("inf"):
            return "∞"
        return f"{v:.{digits}f}{suffix}"
    return f"{v}{suffix}"


def print_metrics(title: str, m: dict) -> None:
    print(f"\n=== {title} ===")
    rows = [
        ("Сделок", _fmt(m["trades"]) + f"  (пропущено: {m['skipped']})"),
        ("Прибыльных", _fmt(m["winrate_pct"], "%") + f"  ({m['wins']} / {m['losses']}, тейков {m['takes']}, стопов {m['stops']})"),
        ("Средняя прибыль / убыток", f"{_fmt(m['avg_win_pct'], '%')} / {_fmt(m['avg_loss_pct'], '%')}"),
        ("Profit factor", _fmt(m["profit_factor"])),
        ("Ожидание на сделку, R", _fmt(m["expectancy_r"], digits=3)),
        ("Итог с комиссиями", _fmt(m["total_return_pct"], "%")),
        ("Итог БЕЗ комиссий", _fmt(m["total_return_ideal_pct"], "%") + f"  (PF {_fmt(m['profit_factor_ideal'])})"),
        ("Уплачено комиссий", _fmt(m["fees_paid"], " $")),
        ("Макс. просадка", _fmt(m["max_drawdown_pct"], "%")),
        ("Купить и держать", _fmt(m["buy_hold_pct"], "%")),
    ]
    for name, value in rows:
        print(f"  {name:<28} {value}")


async def main() -> None:
    p = argparse.ArgumentParser(description="Бэктест стратегий ScalpScannerAI на истории Bybit")
    p.add_argument("--symbols", default="BTCUSDT,ETHUSDT,SOLUSDT")
    p.add_argument("--interval", default="60", help="1,3,5,15,30,60,120,240,360,720,D")
    p.add_argument("--days", type=float, default=365)
    p.add_argument("--strategy", default="fakeout_ema", choices=list(STRATEGIES))
    p.add_argument("--param", action="append", default=[], help="параметр стратегии, напр. rr=2.5")
    p.add_argument("--fee", type=float, default=0.055, help="комиссия за сторону, %%")
    p.add_argument("--slippage", type=float, default=0.02, help="проскальзывание, %%")
    p.add_argument("--sizing", choices=["risk", "fixed"], default="risk")
    p.add_argument("--risk", type=float, default=1.0, help="риск на сделку, %% депозита")
    p.add_argument("--fixed-usd", type=float, default=300.0)
    p.add_argument("--equity", type=float, default=1000.0)
    p.add_argument("--max-bars", type=int, default=0)
    args = p.parse_args()

    params = {}
    for item in args.param:
        k, _, v = item.partition("=")
        params[k.strip()] = float(v)

    cfg = BacktestConfig(
        strategy=args.strategy, params=params, fee_pct=args.fee, slippage_pct=args.slippage,
        initial_equity=args.equity, sizing=args.sizing, risk_pct=args.risk,
        fixed_usd=args.fixed_usd, max_bars_in_trade=args.max_bars,
    )
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

    client = BybitPublic(get_settings().bybit_rest_url)
    results = []
    try:
        for sym in symbols:
            print(f"Загружаю {sym} {args.interval} за {args.days:g} дн...", flush=True)
            df = await client.history(sym, args.interval, args.days)
            print(f"  свечей: {len(df)}, считаю...", flush=True)
            res = await asyncio.to_thread(run_backtest, df, sym, args.interval, cfg)
            results.append(res)
            print_metrics(f"{sym} · {args.strategy}", res["metrics"])
    finally:
        await client.close()

    if len(results) > 1:
        print_metrics("ИТОГО по всем монетам", aggregate(results, cfg.initial_equity)["metrics"])

    trades = [t for r in results for t in r["trades"]]
    if trades:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = OUT_DIR / f"{args.strategy}_{args.interval}_{stamp}.csv"
        tdf = pd.DataFrame(trades)
        for col in ("signal_time", "entry_time", "exit_time"):
            tdf[col] = pd.to_datetime(tdf[col], unit="ms", utc=True).dt.tz_convert(None)
        tdf.to_csv(out, index=False, encoding="utf-8-sig")
        print(f"\nСделки сохранены: {out}")
    print(f"\nПараметры стратегии: {results[0]['params'] if results else params}")
    print(f"Время: {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC")


if __name__ == "__main__":
    asyncio.run(main())
