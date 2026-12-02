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

    # --- Telegram ---
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # --- Rules & state ---
    rules_dir: str = "rules"  # strategy YAML configs (setup params)
    state_dir: str = "state"  # git-backed positions + universe overrides

    # --- Weekly Darvas momentum universe refresh (weekday name) ---
    # "mon" = refresh at the start of each trading week (inside the Monday run).
    momentum_scan_weekday: str = "mon"

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
