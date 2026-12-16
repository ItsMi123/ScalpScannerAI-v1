"""Публичные рыночные данные Bybit (без ключей): тикеры, свечи, история свечей с кэшем на диске."""
import asyncio
import logging
import time
from pathlib import Path

import httpx
import pandas as pd

logger = logging.getLogger(__name__)

# интервал Bybit -> длительность свечи в миллисекундах
INTERVAL_MS: dict[str, int] = {
    "1": 60_000,
    "3": 3 * 60_000,
    "5": 5 * 60_000,
    "15": 15 * 60_000,
    "30": 30 * 60_000,
    "60": 60 * 60_000,
    "120": 120 * 60_000,
    "240": 240 * 60_000,
    "360": 360 * 60_000,
    "720": 720 * 60_000,
    "D": 24 * 60 * 60_000,
}

CANDLE_COLUMNS = ["open_time", "open", "high", "low", "close", "volume", "turnover"]
DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "klines"


class BybitApiError(RuntimeError):
    pass


def _rows_to_df(rows: list[list]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=CANDLE_COLUMNS)
    df = pd.DataFrame([r[:7] for r in rows], columns=CANDLE_COLUMNS)
    df["open_time"] = pd.to_numeric(df["open_time"]).astype("int64")
    for col in CANDLE_COLUMNS[1:]:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    return df.drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)


def drop_unclosed(df: pd.DataFrame, interval: str, now_ms: int | None = None) -> pd.DataFrame:
    """Убирает текущую незакрытую свечу — стратегии работают только по закрытым."""
    if df.empty:
        return df
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    closed = df["open_time"] + INTERVAL_MS[interval] <= now_ms
    return df[closed].reset_index(drop=True)


class BybitPublic:
    def __init__(self, base_url: str = "https://api.bybit.com", transport: httpx.AsyncBaseTransport | None = None):
        self._http = httpx.AsyncClient(base_url=base_url, timeout=15.0, transport=transport)
        self._sem = asyncio.Semaphore(8)  # не долбим биржу сотнями параллельных запросов

    async def close(self) -> None:
        await self._http.aclose()

    async def _get(self, path: str, params: dict) -> dict:
        async with self._sem:
            for attempt in range(3):
                try:
                    resp = await self._http.get(path, params=params)
                    resp.raise_for_status()
                    data = resp.json()
                    if data.get("retCode") != 0:
                        raise BybitApiError(f"Bybit {path}: {data.get('retMsg')} (code {data.get('retCode')})")
                    return data["result"]
                except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                    if attempt == 2:
                        raise BybitApiError(f"Bybit {path} недоступен: {exc}") from exc
                    await asyncio.sleep(1 + attempt)
        raise BybitApiError("unreachable")

    async def tickers(self) -> list[dict]:
        result = await self._get("/v5/market/tickers", {"category": "linear"})
        return result.get("list", [])

    async def klines(self, symbol: str, interval: str, limit: int = 300,
                     start: int | None = None, end: int | None = None) -> pd.DataFrame:
        params = {"category": "linear", "symbol": symbol, "interval": interval, "limit": min(limit, 1000)}
        if start is not None:
            params["start"] = start
        if end is not None:
            params["end"] = end
        result = await self._get("/v5/market/kline", params)
        return _rows_to_df(result.get("list", []))

    async def recent_closed(self, symbol: str, interval: str, limit: int = 300) -> pd.DataFrame:
        step = INTERVAL_MS[interval]
        now = int(time.time() * 1000)
        current_open = now // step * step  # свечи Bybit (и дневные) выровнены по UTC
        # end = последняя мс перед текущей (незакрытой) свечой — получаем ровно limit закрытых
        df = await self.klines(symbol, interval, limit=min(limit, 1000), end=current_open - 1)
        return drop_unclosed(df, interval, now).tail(limit).reset_index(drop=True)

    async def _fetch_range(self, symbol: str, interval: str, start_ms: int, end_ms: int) -> pd.DataFrame:
        """Все свечи в диапазоне [start_ms, end_ms]. Bybit отдаёт до 1000 за раз от новых к старым."""
        parts = []
        cur_end = end_ms
        while cur_end >= start_ms:
            chunk = await self.klines(symbol, interval, limit=1000, start=start_ms, end=cur_end)
            if chunk.empty:
                break
            parts.append(chunk)
            oldest = int(chunk["open_time"].iloc[0])
            if oldest <= start_ms or len(chunk) < 2:
                break
            cur_end = oldest - 1
        if not parts:
            return pd.DataFrame(columns=CANDLE_COLUMNS)
        df = pd.concat(parts)
        return df.drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)

    async def history(self, symbol: str, interval: str, days: float, use_cache: bool = True) -> pd.DataFrame:
        """История закрытых свечей за days дней. Скачанное хранится в backend/data/klines,
        повторный запуск докачивает только недостающее."""
        if interval not in INTERVAL_MS:
            raise ValueError(f"Неподдерживаемый интервал: {interval}")
        now_ms = int(time.time() * 1000)
        start_ms = now_ms - int(days * 24 * 3600 * 1000)
        path = DATA_DIR / f"{symbol}_{interval}.csv"

        cached = pd.DataFrame(columns=CANDLE_COLUMNS)
        if use_cache and path.exists():
            try:
                cached = pd.read_csv(path)
            except Exception:
                logger.warning("Не удалось прочитать кэш %s, качаю заново", path)

        parts = [cached] if not cached.empty else []
        if cached.empty:
            parts.append(await self._fetch_range(symbol, interval, start_ms, now_ms))
        else:
            cmin, cmax = int(cached["open_time"].min()), int(cached["open_time"].max())
            if start_ms < cmin:
                parts.append(await self._fetch_range(symbol, interval, start_ms, cmin - 1))
            if cmax + INTERVAL_MS[interval] < now_ms:
                parts.append(await self._fetch_range(symbol, interval, cmax + 1, now_ms))

        parts = [p for p in parts if not p.empty]
        if not parts:
            return pd.DataFrame(columns=CANDLE_COLUMNS)
        df = pd.concat(parts).drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)
        df = drop_unclosed(df, interval, now_ms)

        if use_cache:
            try:
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                df.to_csv(path, index=False)
            except OSError:
                logger.warning("Не удалось сохранить кэш %s", path)

        return df[df["open_time"] >= start_ms].reset_index(drop=True)
