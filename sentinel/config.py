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

    # --- Paper trading lab ---
    paper_capital: float = 100_000.0  # starting virtual portfolio (INR)
    paper_allocation: float = 10_000.0  # target virtual buy size per trade (INR)

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
