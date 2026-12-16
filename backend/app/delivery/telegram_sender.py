import logging

import httpx

logger = logging.getLogger(__name__)


class TelegramSender:
    def __init__(self, bot_token: str):
        self._bot_token = bot_token
        self._client = httpx.AsyncClient(
            base_url=f"https://api.telegram.org/bot{bot_token}", timeout=15.0
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def send(self, chat_id: str, text: str) -> None:
        try:
            resp = await self._client.post(
                "/sendMessage",
                json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
            )
            resp.raise_for_status()
        except httpx.HTTPError:
            logger.exception("Не удалось отправить сообщение в Telegram chat_id=%s", chat_id)
