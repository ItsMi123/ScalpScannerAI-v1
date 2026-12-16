"""Поддельный Bybit для тестов: отдаёт синтетические тикеры и свечи без интернета."""
import time

import httpx
import numpy as np

from app.market.bybit_public import INTERVAL_MS

SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "DOGEUSDT", "BTCPERP"]


def _series(symbol: str, interval: str, start_ms: int, end_ms: int) -> list[list[str]]:
    step = INTERVAL_MS[interval]
    first = (start_ms // step) * step
    times = np.arange(first, end_ms + 1, step, dtype=np.int64)
    if len(times) == 0:
        return []
    seed = sum(map(ord, symbol)) + len(interval)
    # детерминированная «цена» от времени — одинаковая при любых диапазонах запроса
    base = 100 + (seed % 50)
    x = times / step
    close = base * (1 + 0.05 * np.sin(x / 40 + seed) + 0.02 * np.sin(x / 7 + seed * 2))
    open_ = base * (1 + 0.05 * np.sin((x - 1) / 40 + seed) + 0.02 * np.sin((x - 1) / 7 + seed * 2))
    wick = 0.004 + 0.006 * (np.sin(x * 1.7 + seed) > 0.9)
    high = np.maximum(open_, close) * (1 + 0.002)
    low = np.minimum(open_, close) * (1 - wick)
    rows = [[str(int(t)), f"{o:.6f}", f"{h:.6f}", f"{l:.6f}", f"{c:.6f}", "10", "1000"]
            for t, o, h, l, c in zip(times, open_, high, low, close)]
    return rows[::-1]  # как Bybit: от новых к старым


def handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    q = request.url.params
    if path == "/v5/market/tickers":
        lst = []
        for i, s in enumerate(SYMBOLS):
            lst.append({
                "symbol": s, "lastPrice": str(100 + i), "prevPrice1h": str(99 + i),
                "price24hPcnt": str(0.01 * (i - 2)), "highPrice24h": str(110 + i),
                "lowPrice24h": str(95 + i), "turnover24h": str(10 ** (9 - i)),
                "volume24h": "1000", "fundingRate": "0.0001", "openInterestValue": "5000000",
                "nextFundingTime": "1700000000000",
            })
        return httpx.Response(200, json={"retCode": 0, "retMsg": "OK", "result": {"list": lst}})
    if path == "/v5/market/kline":
        interval = q["interval"]
        limit = int(q.get("limit", 200))
        now = int(time.time() * 1000)
        end = int(q.get("end", now))
        start = int(q.get("start", end - INTERVAL_MS[interval] * (limit - 1)))
        rows = _series(q["symbol"], interval, start, min(end, now))[:limit]
        return httpx.Response(200, json={"retCode": 0, "retMsg": "OK", "result": {"list": rows}})
    return httpx.Response(404, json={"retCode": 10001, "retMsg": "not found"})


def transport() -> httpx.MockTransport:
    return httpx.MockTransport(handler)
