import asyncio

from app.core.db import Base, engine
from app.core.db_models import SignalRecord, StrategyConfig, Subscription, User  # noqa: F401 — регистрирует модели


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("Таблицы созданы.")


if __name__ == "__main__":
    asyncio.run(init_db())
    