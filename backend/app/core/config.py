from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # Bybit
    bybit_ws_public_url: str = "wss://stream.bybit.com/v5/public/linear"
    bybit_rest_url: str = "https://api.bybit.com"

    # Redis (message bus)
    redis_url: str = "redis://localhost:6379/0"
    signals_stream: str = "signals.raw"
    market_data_stream_prefix: str = "market.candles"

    # Postgres
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/scalpscanner"

    # Scanning
    symbols: list[str] = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    timeframe_minutes: int = 5

    # App
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
