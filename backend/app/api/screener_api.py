"""REST API для веб-интерфейса: скринер, сигналы, свечи, бэктест."""
import asyncio
import json
import logging
import time

import redis.asyncio as redis
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.backtest.engine import BacktestConfig, aggregate, json_safe, run_backtest
from app.core.config import get_settings
from app.market.bybit_public import INTERVAL_MS, BybitApiError
from app.scanner.indicators import calculate_ema
from app.strategy.registry import STRATEGIES, describe_strategies, resolved_params

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

MAX_BACKTEST_BARS = 120_000
_backtest_lock = asyncio.Lock()


def _state(request: Request):
    return request.app.state


@router.get("/strategies")
async def strategies():
    return describe_strategies()


@router.get("/screener")
async def screener(request: Request):
    st = _state(request)
    latest = st.scanner.latest_by_symbol()
    rows = []
    for r in st.screener.rows:
        sig = latest.get(r["symbol"])
        rows.append(r | {"signal": sig})
    return {
        "updated_at": st.screener.updated_at,
        "error": st.screener.error,
        "rows": rows,
        "scan": st.scanner.status(),
    }


@router.get("/signals")
async def signals(request: Request, limit: int = Query(200, ge=1, le=1000)):
    st = _state(request)
    merged: dict[str, dict] = {s["id"]: s for s in st.scanner.signals}
    # сигналы старого пайплайна (ingest -> scanner consumer), если Redis запущен
    settings = get_settings()
    try:
        client = redis.from_url(settings.redis_url, decode_responses=True,
                                socket_timeout=2, socket_connect_timeout=2)
        try:
            for _id, fields in await client.xrevrange(settings.signals_stream, count=limit):
                if fields.get("id") and fields["id"] not in merged:
                    merged[fields["id"]] = fields
        finally:
            await client.aclose()
    except Exception:
        pass
    items = sorted(merged.values(), key=lambda f: str(f.get("created_at", "")), reverse=True)
    return {"signals": items[:limit]}


@router.get("/scan/status")
async def scan_status(request: Request):
    return _state(request).scanner.status()


class ScanConfigIn(BaseModel):
    enabled: bool | None = None
    interval: str | None = None
    top_n: int | None = None
    min_turnover_usd: float | None = None
    strategies: list[str] | None = None
    strategy_params: dict[str, dict] | None = None


@router.put("/scan/config")
async def scan_config(request: Request, body: ScanConfigIn):
    try:
        _state(request).scanner.configure(
            enabled=body.enabled, interval=body.interval, top_n=body.top_n,
            min_turnover=body.min_turnover_usd, strategies=body.strategies,
            strategy_params=body.strategy_params,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _state(request).scanner.status()


@router.post("/scan/run")
async def scan_run(request: Request):
    new = await _state(request).scanner.scan_once()
    return {"new_signals": new, "status": _state(request).scanner.status()}


@router.get("/candles")
async def candles(
    request: Request,
    symbol: str,
    interval: str = "60",
    limit: int = Query(1000, ge=50, le=1000),
    strategy: str | None = None,
    params: str | None = None,
):
    """Свечи для графика + EMA стратегии + сделки её бэктеста по этим свечам (для отметок)."""
    if interval not in INTERVAL_MS:
        raise HTTPException(400, f"Неподдерживаемый интервал: {interval}")
    client = _state(request).bybit
    try:
        df = await client.recent_closed(symbol.upper(), interval, limit)
    except BybitApiError as exc:
        raise HTTPException(502, str(exc))
    if df.empty:
        raise HTTPException(404, f"Нет данных по {symbol}")

    out = {
        "symbol": symbol.upper(),
        "interval": interval,
        "candles": df[["open_time", "open", "high", "low", "close", "volume"]].to_dict("records"),
        "emas": {},
        "trades": [],
        "metrics": None,
    }
    if strategy:
        if strategy not in STRATEGIES:
            raise HTTPException(400, f"Неизвестная стратегия: {strategy}")
        try:
            p = json.loads(params) if params else {}
        except json.JSONDecodeError:
            raise HTTPException(400, "params должен быть JSON")
        rp = resolved_params(strategy, p)
        for key in STRATEGIES[strategy].chart_emas:
            period = int(rp[key])
            out["emas"][f"EMA {period}"] = [
                {"time": int(t), "value": float(v)}
                for t, v in zip(df["open_time"], calculate_ema(df, period))
            ]
        res = await asyncio.to_thread(run_backtest, df, symbol.upper(), interval,
                                      BacktestConfig(strategy=strategy, params=p))
        out["trades"] = res["trades"]
        out["metrics"] = res["metrics"]
    return json_safe(out)


class BacktestIn(BaseModel):
    symbols: list[str] = Field(default_factory=lambda: ["BTCUSDT"])
    interval: str = "60"
    days: float = 180
    strategy: str = "fakeout_ema"
    params: dict = Field(default_factory=dict)
    fee_pct: float = 0.055
    slippage_pct: float = 0.02
    initial_equity: float = 1000.0
    sizing: str = "risk"
    risk_pct: float = 1.0
    fixed_usd: float = 300.0
    max_leverage: float = 5.0
    max_bars_in_trade: int = 0


@router.post("/backtest")
async def backtest(request: Request, body: BacktestIn):
    if body.strategy not in STRATEGIES:
        raise HTTPException(400, f"Неизвестная стратегия: {body.strategy}")
    if body.interval not in INTERVAL_MS:
        raise HTTPException(400, f"Неподдерживаемый интервал: {body.interval}")
    symbols = [s.strip().upper() for s in body.symbols if s.strip()][:20]
    if not symbols:
        raise HTTPException(400, "Укажите хотя бы одну монету")
    bars = body.days * 24 * 3600 * 1000 / INTERVAL_MS[body.interval]
    if bars > MAX_BACKTEST_BARS:
        raise HTTPException(400, f"Слишком длинный период: {bars:,.0f} свечей на монету "
                                 f"(максимум {MAX_BACKTEST_BARS:,}). Уменьшите дни или возьмите таймфрейм крупнее.")
    if body.sizing not in ("risk", "fixed"):
        raise HTTPException(400, "sizing: risk или fixed")

    cfg = BacktestConfig(
        strategy=body.strategy, params=body.params, fee_pct=body.fee_pct,
        slippage_pct=body.slippage_pct, initial_equity=body.initial_equity,
        sizing=body.sizing, risk_pct=body.risk_pct, fixed_usd=body.fixed_usd,
        max_leverage=body.max_leverage, max_bars_in_trade=body.max_bars_in_trade,
    )
    client = _state(request).bybit
    t0 = time.time()
    async with _backtest_lock:  # бэктесты тяжёлые — по одному
        results = []
        for sym in symbols:
            try:
                df = await client.history(sym, body.interval, body.days)
            except BybitApiError as exc:
                raise HTTPException(502, f"{sym}: {exc}")
            if df.empty:
                raise HTTPException(404, f"Нет данных по {sym}")
            results.append(await asyncio.to_thread(run_backtest, df, sym, body.interval, cfg))

    summary = aggregate(results, cfg.initial_equity)
    for r in results:  # в интерфейс отдаём последние 1000 сделок на монету, чтобы не раздувать ответ
        r["trades_total"] = len(r["trades"])
        r["trades"] = r["trades"][-1000:]
    return json_safe({
        "results": results,
        "summary": summary,
        "elapsed_sec": round(time.time() - t0, 1),
    })
