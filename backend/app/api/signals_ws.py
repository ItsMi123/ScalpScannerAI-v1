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


async def broadcast(fields: dict) -> None:
    """Отправить сигнал всем открытым вкладкам."""
    dead = []
    for ws in list(_active_connections):
        try:
            await ws.send_json(fields)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _active_connections.discard(ws)


async def broadcast_signals_loop() -> None:
    """Фоновая задача: читает signals_stream и рассылает всем подключённым клиентам.

    Если Redis не запущен — не падает, а пробует переподключиться раз в 30 секунд
    (скринер и сканер сигналов работают и без Redis).
    """
    settings = get_settings()
    last_id = "$"
    warned = False

    while True:
        redis_client = redis.from_url(settings.redis_url, decode_responses=True,
                                      socket_connect_timeout=3)
        try:
            await redis_client.ping()
            warned = False
            while True:
                results = await redis_client.xread({settings.signals_stream: last_id}, block=5000, count=20)
                for _stream_key, messages in results or []:
                    for msg_id, fields in messages:
                        last_id = msg_id
                        await broadcast(fields)
        except asyncio.CancelledError:
            await redis_client.aclose()
            raise
        except Exception as exc:
            if not warned:
                logger.info("Redis недоступен (%s) — сигналы из стрима не транслируются, повтор через 30 с", exc)
                warned = True
            await redis_client.aclose()
            await asyncio.sleep(30)
