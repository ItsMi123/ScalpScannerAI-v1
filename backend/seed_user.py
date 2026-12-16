import asyncio

from app.core.config import get_settings
from app.core.db import async_session
from app.core.db_models import Subscription, User


async def seed() -> None:
    async with async_session() as session:
        user = User(
            email="owner@scalpscanner.local",
            hashed_password="not-used-yet",
        )
        session.add(user)
        await session.flush()

        subscription = Subscription(
            user_id=user.id,
            symbols=None,
            strategies=None,
            min_confidence=0.0,
            delivery_channel="telegram",
            telegram_chat_id=get_settings().tg_chat_id or None,
        )
        session.add(subscription)

        await session.commit()
        print(f"Создан пользователь {user.id}, подписка {subscription.id}")


if __name__ == "__main__":
    asyncio.run(seed())
