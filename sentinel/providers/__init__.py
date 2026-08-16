"""Market-data providers.

A provider streams (or polls) live-ish prices for a set of symbols and pushes
normalized ticks — ``{instrument, ltp, prev_close, day_open}`` — to a callback.
The rest of Sentinel (rules, alerts, storage, PWA) is provider-agnostic, so
Yahoo (free, delayed) and Kite (paid, real-time) are interchangeable.
"""

from __future__ import annotations

from ..config import Settings
from .base import MarketDataProvider, TickCallback


def create_provider(settings: Settings) -> MarketDataProvider:
    name = (settings.provider or "yahoo").lower()
    if name == "yahoo":
        from .yahoo import YahooProvider

        return YahooProvider(poll_interval=settings.poll_interval_seconds)
    if name == "kite":
        from .kite_provider import KiteProvider

        return KiteProvider(settings)
    raise ValueError(f"unknown provider: {settings.provider!r} (use 'yahoo' or 'kite')")


__all__ = ["MarketDataProvider", "TickCallback", "create_provider"]
