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

    # --- DeepSeek AI trader (optional experiment) ---
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"
    ai_time_budget_seconds: int = 300  # hard 5-minute wall-clock deadline

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)

    @property
    def deepseek_configured(self) -> bool:
        return bool(self.deepseek_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
