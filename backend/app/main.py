import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.screener_api import router as screener_router
from app.api.signals_ws import broadcast, broadcast_signals_loop, router as signals_router
from app.core.config import get_settings
from app.market.bybit_public import BybitPublic
from app.market.screener import ScreenerService
from app.market.signal_scanner import SignalScanner

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)  # не засорять лог запросом тикеров каждые 5 с

WEB_DIR = Path(__file__).resolve().parent / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    bybit = BybitPublic(settings.bybit_rest_url)
    screener = ScreenerService(bybit, settings.screener_refresh_seconds)
    scanner = SignalScanner(settings, bybit, screener, broadcast=broadcast)
    app.state.bybit = bybit
    app.state.screener = screener
    app.state.scanner = scanner

    tasks = [
        asyncio.create_task(broadcast_signals_loop()),
        asyncio.create_task(screener.run()),
        asyncio.create_task(scanner.run()),
    ]
    yield
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await scanner.close()
    await bybit.close()


app = FastAPI(title="ScalpScannerAI", lifespan=lifespan)
app.include_router(signals_router)
app.include_router(screener_router)


@app.get("/health")
async def health():
    return {"status": "ok"}


# Веб-интерфейс скринера: http://localhost:8000/
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
