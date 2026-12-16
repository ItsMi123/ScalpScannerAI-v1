"""Сохраняет ключи Bybit владельца в БД в зашифрованном виде.

Ключи берутся из backend/.env (BYBIT_API_KEY, BYBIT_API_SECRET) — в коде их хранить нельзя.
"""
import asyncio

from sqlalchemy import select

from app.core.config import get_settings
from app.core.crypto import encrypt, get_cipher
from app.core.db import async_session
from app.core.db_models import ExchangeCredentials, User

USER_EMAIL = "owner@scalpscanner.local"


async def seed_credentials() -> None:
    settings = get_settings()
    if not (settings.bybit_api_key and settings.bybit_api_secret):
        print("Задайте BYBIT_API_KEY и BYBIT_API_SECRET в backend/.env")
        return
    cipher = get_cipher(settings.encryption_key)

    async with async_session() as session:
        result = await session.execute(select(User).where(User.email == USER_EMAIL))
        user = result.scalars().first()
        if user is None:
            print("Пользователь не найден — сначала запустите seed_user.py")
            return

        creds = ExchangeCredentials(
            user_id=user.id,
            exchange="bybit",
            encrypted_api_key=encrypt(cipher, settings.bybit_api_key),
            encrypted_api_secret=encrypt(cipher, settings.bybit_api_secret),
        )
        session.add(creds)
        await session.commit()
        print(f"Сохранены ключи Bybit для пользователя {user.id}")


if __name__ == "__main__":
    asyncio.run(seed_credentials())
