"""Сканер сигналов для скринера.

На закрытии каждой свечи выбранного таймфрейма берёт топ монет по обороту,
скачивает последние 300 закрытых свечей и прогоняет через стратегии из реестра —
тот же код, что в бэктесте. Новые сигналы:
- хранятся в памяти (видны в интерфейсе),
- рассылаются открытым вкладкам по WebSocket,
- публикуются в Redis-стрим signals.raw, если Redis запущен (тогда их подхватит и Delivery Gateway),
- отправляются в Telegram, если заданы TG_BOT_TOKEN и TG_CHAT_ID.
Никаких ордеров сканер не выставляет.
"""
import asyncio
import logging
import time
from collections import deque
from datetime import datetime, timezone
from typing import Awaitable, Callable

import httpx
import redis.asyncio as redis

from app.core.config import Settings
from app.core.models import Signal
from app.market.bybit_public import INTERVAL_MS, BybitPublic
from app.market.screener import ScreenerService
from app.risk.manager import RiskManager
from app.strategy.registry import STRATEGIES, build_strategy

logger = logging.getLogger(__name__)

SCAN_DELAY_SECONDS = 5  # ждём немного после закрытия свечи, чтобы биржа её зафиксировала


def signal_to_fields(signal: Signal, bar_time: int | None) -> dict:
    return {
        "id": signal.id,
        "symbol": signal.symbol,
        "timeframe": signal.timeframe,
        "side": signal.side.value,
        "strategy": signal.strategy,
        "entry": signal.entry,
        "stop_loss": signal.stop_loss,
        "take_profit": signal.take_profit,
        "confidence": signal.confidence,
        "created_at": signal.created_at.isoformat(),
        "dedup_key": signal.dedup_key,
        "bar_time": bar_time,
    }


class SignalScanner:
    def __init__(
        self,
        settings: Settings,
        client: BybitPublic,
        screener: ScreenerService,
        broadcast: Callable[[dict], Awaitable[None]] | None = None,
    ):
        self._settings = settings
        self._client = client
        self._screener = screener
        self._broadcast = broadcast
        self.enabled = settings.scan_enabled
        self.interval = settings.scan_interval if settings.scan_interval in INTERVAL_MS else "60"
        self.top_n = settings.scan_top_n
        self.min_turnover = settings.scan_min_turnover_usd
        self.strategies = [s for s in settings.scan_strategies if s in STRATEGIES]
        self.strategy_params: dict[str, dict] = {}

        self.signals: deque[dict] = deque(maxlen=500)
        self._seen: set[str] = set()
        self.last_scan_at: float | None = None
        self.last_scan_bar: int | None = None
        self.last_scan_symbols = 0
        self.last_errors: list[str] = []
        self.scanning = False
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()

        self._redis: redis.Redis | None = None
        self._redis_retry_at = 0.0
        self.redis_ok = False

    # ---------- состояние для API ----------
    def status(self) -> dict:
        return {
            "enabled": self.enabled,
            "interval": self.interval,
            "top_n": self.top_n,
            "min_turnover_usd": self.min_turnover,
            "strategies": self.strategies,
            "strategy_params": self.strategy_params,
            "last_scan_at": self.last_scan_at,
            "last_scan_bar": self.last_scan_bar,
            "last_scan_symbols": self.last_scan_symbols,
            "next_scan_at": self._next_close_ms() / 1000 + SCAN_DELAY_SECONDS,
            "scanning": self.scanning,
            "errors": self.last_errors[-5:],
            "redis_ok": self.redis_ok,
            "telegram": bool(self._settings.tg_bot_token and self._settings.tg_chat_id),
        }

    def configure(self, *, enabled=None, interval=None, top_n=None, min_turnover=None,
                  strategies=None, strategy_params=None) -> None:
        if enabled is not None:
            self.enabled = bool(enabled)
        if interval is not None:
            if interval not in INTERVAL_MS:
                raise ValueError(f"Неподдерживаемый интервал: {interval}")
            self.interval = interval
        if top_n is not None:
            self.top_n = max(1, min(int(top_n), 200))
        if min_turnover is not None:
            self.min_turnover = max(0.0, float(min_turnover))
        if strategies is not None:
            unknown = [s for s in strategies if s not in STRATEGIES]
            if unknown:
                raise ValueError(f"Неизвестные стратегии: {unknown}")
            self.strategies = list(strategies)
        if strategy_params is not None:
            for name in strategy_params:
                if name not in STRATEGIES:
                    raise ValueError(f"Неизвестная стратегия: {name}")
            self.strategy_params = {k: dict(v) for k, v in strategy_params.items()}
        self._wake.set()

    def latest_by_symbol(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for s in self.signals:  # от старых к новым — новые перезапишут
            out[s["symbol"]] = s
        return out

    # ---------- основной цикл ----------
    def _next_close_ms(self) -> int:
        step = INTERVAL_MS[self.interval]
        now = int(time.time() * 1000)
        return (now // step + 1) * step

    def _last_closed_bar_ms(self) -> int:
        step = INTERVAL_MS[self.interval]
        now = int(time.time() * 1000) - SCAN_DELAY_SECONDS * 1000
        return (now // step - 1) * step

    async def run(self) -> None:
        await self._screener.wait_ready()
        while True:
            try:
                bar = self._last_closed_bar_ms()
                if self.enabled and bar != self.last_scan_bar:
                    await self.scan_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Сканер: ошибка цикла")
                self.last_errors.append(f"{datetime.now():%H:%M:%S} {exc}")
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=10)
            except asyncio.TimeoutError:
                pass

    async def scan_once(self) -> list[dict]:
        async with self._lock:
            self.scanning = True
            try:
                return await self._scan()
            finally:
                self.scanning = False

    async def _scan(self) -> list[dict]:
        bar = self._last_closed_bar_ms()
        symbols = self._screener.top_symbols(self.top_n, self.min_turnover)
        for s in self._settings.symbols:
            if s not in symbols:
                symbols.append(s)
        strategies = [(name, build_strategy(name, self.strategy_params.get(name))) for name in self.strategies]
        errors: list[str] = []
        found: list[dict] = []

        async def scan_symbol(symbol: str) -> None:
            try:
                df = await self._client.recent_closed(symbol, self.interval, 300)
            except Exception as exc:
                errors.append(f"{symbol}: {exc}")
                return
            if df.empty:
                return
            bar_time = int(df["open_time"].iloc[-1])
            for name, strat in strategies:
                try:
                    sig = strat.evaluate(symbol, self.interval, df)
                except Exception as exc:
                    errors.append(f"{symbol}/{name}: {exc}")
                    continue
                if sig is not None:
                    found.append(signal_to_fields(sig, bar_time))

        await asyncio.gather(*(scan_symbol(s) for s in symbols))

        new = []
        for fields in sorted(found, key=lambda f: f["symbol"]):
            if fields["id"] in self._seen:
                continue
            self._seen.add(fields["id"])
            self.signals.append(fields)
            new.append(fields)
            await self._deliver(fields)

        self.last_scan_at = time.time()
        self.last_scan_bar = bar
        self.last_scan_symbols = len(symbols)
        if errors:
            stamp = f"{datetime.now():%H:%M:%S}"
            self.last_errors.extend(f"{stamp} {e}" for e in errors[:5])
            self.last_errors = self.last_errors[-20:]
        logger.info("Скан %s: монет %s, новых сигналов %s", self.interval, len(symbols), len(new))
        return new

    # ---------- доставка ----------
    async def _deliver(self, fields: dict) -> None:
        if self._broadcast:
            try:
                await self._broadcast(fields)
            except Exception:
                logger.exception("WebSocket рассылка не удалась")
        await self._publish_redis(fields)
        await self._send_telegram(fields)

    async def _get_redis(self) -> redis.Redis | None:
        if self._redis is not None:
            return self._redis
        if time.time() < self._redis_retry_at:
            return None
        try:
            client = redis.from_url(self._settings.redis_url, decode_responses=True,
                                    socket_timeout=3, socket_connect_timeout=3)
            await client.ping()
            self._redis = client
            self.redis_ok = True
            return client
        except Exception:
            self.redis_ok = False
            self._redis_retry_at = time.time() + 60
            return None

    async def _publish_redis(self, fields: dict) -> None:
        client = await self._get_redis()
        if client is None:
            return
        try:
            if not await RiskManager(client).check(fields["symbol"]):
                return
            if not await client.set(f"dedup:{fields['dedup_key']}", "1", nx=True, ex=3600):
                return
            payload = {k: ("" if v is None else v) for k, v in fields.items()}
            await client.xadd(self._settings.signals_stream, payload)
        except Exception as exc:
            logger.warning("Redis недоступен, сигнал только в интерфейсе: %s", exc)
            self._redis = None
            self.redis_ok = False
            self._redis_retry_at = time.time() + 60

    async def _send_telegram(self, f: dict) -> None:
        token, chat = self._settings.tg_bot_token, self._settings.tg_chat_id
        if not (token and chat):
            return
        side = "🟢 LONG" if f["side"] == "long" else "🔴 SHORT"
        stop_pct = abs(f["entry"] - f["stop_loss"]) / f["entry"] * 100
        take_pct = abs(f["take_profit"] - f["entry"]) / f["entry"] * 100
        text = (
            f"{side} {f['symbol']} · {f['timeframe']}\n"
            f"Стратегия: {f['strategy']}\n"
            f"Вход: {f['entry']:.6g}\n"
            f"Стоп: {f['stop_loss']:.6g} (−{stop_pct:.2f}%)\n"
            f"Тейк: {f['take_profit']:.6g} (+{take_pct:.2f}%)\n"
            f"Это сигнал, а не рекомендация. Сделки бот не открывает."
        )
        try:
            async with httpx.AsyncClient(timeout=10) as http:
                await http.post(f"https://api.telegram.org/bot{token}/sendMessage",
                                json={"chat_id": chat, "text": text})
        except Exception as exc:
            logger.warning("Telegram не отправлен: %s", exc)

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
