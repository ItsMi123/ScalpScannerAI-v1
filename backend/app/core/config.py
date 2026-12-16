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

    # Telegram (delivery)
    tg_bot_token: str = ""

    # App
    log_level: str = "INFO"
    
    dry_run: bool = True
    encryption_key: str = ""

    # Скринер (веб-интерфейс)
    screener_refresh_seconds: int = 5
    # Сканер сигналов внутри API: проверяет топ монет по обороту на закрытии каждой свечи
    scan_enabled: bool = True
    scan_interval: str = "60"            # таймфрейм свечей для сигналов: 5, 15, 30, 60, 240...
    scan_top_n: int = 30                 # сколько самых ликвидных монет сканировать
    scan_min_turnover_usd: float = 10_000_000
    scan_strategies: list[str] = ["fakeout_ema_v2", "fakeout_ema", "ema_crossover"]
    # Telegram-уведомления о сигналах напрямую из сканера (без Postgres/подписок)
    tg_chat_id: str = ""

    # Ключи Bybit для seed_credentials.py (хранятся только в .env, в коде их быть не должно)
    bybit_api_key: str = ""
    bybit_api_secret: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
