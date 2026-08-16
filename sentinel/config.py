"""Central configuration, driven by environment variables (prefix ``SENTINEL_``)."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="SENTINEL_",
        extra="ignore",
    )

    # --- Market data provider: "yahoo" (free, delayed, polled) or "kite" (paid, real-time) ---
    provider: str = "yahoo"
    poll_interval_seconds: int = 60  # yahoo polling cadence

    # --- Kite Connect (only needed when provider="kite") ---
    kite_api_key: str = ""
    kite_api_secret: str = ""

    # --- Telegram ---
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # --- Web dashboard ---
    host: str = "0.0.0.0"
    port: int = 8000
    dashboard_secret: str = "change-me"

    # --- Storage & rules ---
    database_url: str = "sqlite:///sentinel.db"
    rules_dir: str = "rules"

    # --- Market hours (IST, 24h "HH:MM") ---
    market_open: str = "09:15"
    market_close: str = "15:30"

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)

    @property
    def kite_configured(self) -> bool:
        return bool(self.kite_api_key and self.kite_api_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
