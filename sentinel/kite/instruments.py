"""Instrument master — resolve ``EXCHANGE:TRADINGSYMBOL`` <-> instrument_token.

The full instrument dump changes daily; refresh it each morning. We keep an
in-memory map keyed by ``"EXCHANGE:TRADINGSYMBOL"``.
"""

from __future__ import annotations

import logging

from kiteconnect import KiteConnect

log = logging.getLogger(__name__)


class InstrumentMaster:
    def __init__(self, kite: KiteConnect) -> None:
        self._kite = kite
        self._by_symbol: dict[str, int] = {}
        self._by_token: dict[int, str] = {}

    def refresh(self) -> int:
        """Download the instrument dump and rebuild the lookup maps."""
        instruments = self._kite.instruments()
        by_symbol: dict[str, int] = {}
        by_token: dict[int, str] = {}
        for inst in instruments:
            key = f"{inst['exchange']}:{inst['tradingsymbol']}"
            token = int(inst["instrument_token"])
            by_symbol[key] = token
            by_token[token] = key
        self._by_symbol, self._by_token = by_symbol, by_token
        log.info("instrument master refreshed: %d instruments", len(by_symbol))
        return len(by_symbol)

    def token_for(self, symbol: str) -> int | None:
        return self._by_symbol.get(symbol)

    def symbol_for(self, token: int) -> str | None:
        return self._by_token.get(token)

    def tokens_for(self, symbols: list[str]) -> dict[str, int]:
        """Resolve many symbols; unknown ones are omitted (and logged)."""
        out: dict[str, int] = {}
        for s in symbols:
            token = self._by_symbol.get(s)
            if token is None:
                log.warning("unknown instrument symbol: %s", s)
            else:
                out[s] = token
        return out
