import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.signals_ws import broadcast_signals_loop, router as signals_router

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(broadcast_signals_loop())
    yield
    task.cancel()


app = FastAPI(title="ScalpScannerAI Signals API", lifespan=lifespan)
app.include_router(signals_router)


@app.get("/health")
async def health():
    return {"status": "ok"}
