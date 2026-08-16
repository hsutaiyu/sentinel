"""Kite Connect as a provider — real-time WebSocket ticks (paid, needs login).

Wraps the ``sentinel.kite`` building blocks behind the provider interface so it
is interchangeable with the free Yahoo provider. Requires a valid daily Kite
session; if not logged in, it logs a warning and stays idle (the dashboard's
"Login to Kite" flow mints the token, shared via ``kite_session.json``).
"""

from __future__ import annotations

import logging

from ..config import Settings
from .base import MarketDataProvider, TickCallback

log = logging.getLogger(__name__)


class KiteProvider(MarketDataProvider):
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._stream = None

    def start(self, symbols: list[str], on_tick: TickCallback) -> None:
        s = self._settings
        if not s.kite_configured:
            log.warning("Kite not configured — set SENTINEL_KITE_API_KEY/SECRET.")
            return

        from ..kite import InstrumentMaster, KiteSession
        from ..kite.streaming import TickerStream

        session = KiteSession(s.kite_api_key, s.kite_api_secret)
        if not session.is_authenticated:
            log.warning("Kite not logged in for today — log in via the dashboard, then restart.")
            return

        instruments = InstrumentMaster(session.kite)
        instruments.refresh()
        self._stream = TickerStream(s.kite_api_key, session.access_token, instruments, on_tick)
        self._stream.set_symbols(symbols)
        self._stream.start(threaded=True)

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
