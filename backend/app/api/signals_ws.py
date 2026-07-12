import asyncio
import logging

import redis.asyncio as redis
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.config import get_settings

logger = logging.getLogger(__name__)
router = APIRouter()

# Живые подключения — для MVP держим в памяти процесса.
# При горизонтальном масштабировании API за балансировщиком нагрузки
# каждый инстанс сам подписан на Redis Stream, поэтому фанаут работает
# корректно вне зависимости от того, на какой инстанс попал клиент.
_active_connections: set[WebSocket] = set()


@router.websocket("/ws/signals")
async def signals_ws(websocket: WebSocket):
    await websocket.accept()
    _active_connections.add(websocket)
    try:
        while True:
            # держим соединение живым; клиент не обязан ничего слать
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        _active_connections.discard(websocket)


async def broadcast_signals_loop() -> None:
    """Фоновая задача: читает signals_stream и рассылает всем подключённым клиентам."""
    settings = get_settings()
    redis_client = redis.from_url(settings.redis_url, decode_responses=True)
    last_id = "$"

    while True:
        results = await redis_client.xread({settings.signals_stream: last_id}, block=5000, count=20)
        for _stream_key, messages in results or []:
            for msg_id, fields in messages:
                last_id = msg_id
                dead = []
                for ws in _active_connections:
                    try:
                        await ws.send_json(fields)
                    except Exception:
                        dead.append(ws)
                for ws in dead:
                    _active_connections.discard(ws)
