"""Скринер: снимок всех USDT-фьючерсов Bybit, обновляется в фоне каждые N секунд."""
import asyncio
import logging
import time

from app.market.bybit_public import BybitPublic

logger = logging.getLogger(__name__)


def _f(value, default=None):
    try:
        if value in (None, ""):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def ticker_to_row(t: dict) -> dict | None:
    symbol = t.get("symbol", "")
    if not symbol.endswith("USDT"):
        return None
    price = _f(t.get("lastPrice"))
    if not price:
        return None
    prev_1h = _f(t.get("prevPrice1h"))
    high, low = _f(t.get("highPrice24h")), _f(t.get("lowPrice24h"))
    pct_24h = _f(t.get("price24hPcnt"))
    funding = _f(t.get("fundingRate"))
    return {
        "symbol": symbol,
        "price": price,
        "change_1h_pct": (price / prev_1h - 1) * 100 if prev_1h else None,
        "change_24h_pct": pct_24h * 100 if pct_24h is not None else None,
        "high_24h": high,
        "low_24h": low,
        "volatility_24h_pct": (high - low) / low * 100 if high and low else None,
        "turnover_24h": _f(t.get("turnover24h"), 0.0),
        "volume_24h": _f(t.get("volume24h"), 0.0),
        "funding_rate_pct": funding * 100 if funding is not None else None,
        "next_funding_time": int(_f(t.get("nextFundingTime"), 0) or 0) or None,
        "open_interest_usd": _f(t.get("openInterestValue")),
    }


class ScreenerService:
    def __init__(self, client: BybitPublic, refresh_seconds: int = 5):
        self._client = client
        self._refresh = max(2, refresh_seconds)
        self.rows: list[dict] = []
        self.updated_at: float | None = None
        self.error: str | None = None
        self._ready = asyncio.Event()

    async def refresh(self) -> None:
        tickers = await self._client.tickers()
        rows = [r for r in (ticker_to_row(t) for t in tickers) if r]
        rows.sort(key=lambda r: r["turnover_24h"], reverse=True)
        self.rows = rows
        self.updated_at = time.time()
        self.error = None
        self._ready.set()

    async def wait_ready(self, timeout: float = 15) -> bool:
        try:
            await asyncio.wait_for(self._ready.wait(), timeout)
            return True
        except asyncio.TimeoutError:
            return False

    def top_symbols(self, n: int, min_turnover: float = 0.0) -> list[str]:
        return [r["symbol"] for r in self.rows if r["turnover_24h"] >= min_turnover][:n]

    async def run(self) -> None:
        while True:
            try:
                await self.refresh()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # сеть, биржа — показываем ошибку в интерфейсе и пробуем снова
                self.error = str(exc)
                logger.warning("Скринер: не удалось обновить тикеры: %s", exc)
            await asyncio.sleep(self._refresh)
