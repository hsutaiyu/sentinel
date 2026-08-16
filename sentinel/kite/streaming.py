"""WebSocket streaming via KiteTicker.

Subscribes to a set of instrument tokens and forwards normalized ticks to a
callback. Normalization turns Kite's raw tick into the dict shape the rule engine
expects (``instrument``, ``ltp``, ``prev_close``, ``day_open``).
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from kiteconnect import KiteTicker

from .instruments import InstrumentMaster

log = logging.getLogger(__name__)

TickCallback = Callable[[dict], None]


class TickerStream:
    def __init__(
        self,
        api_key: str,
        access_token: str,
        instruments: InstrumentMaster,
        on_tick: TickCallback,
    ) -> None:
        self._instruments = instruments
        self._on_tick = on_tick
        self._tokens: list[int] = []
        self.ticker = KiteTicker(api_key, access_token)
        self.ticker.on_connect = self._handle_connect
        self.ticker.on_ticks = self._handle_ticks
        self.ticker.on_close = self._handle_close
        self.ticker.on_error = self._handle_error

    def set_symbols(self, symbols: list[str]) -> None:
        """Resolve symbols to tokens for the next (re)subscribe."""
        self._tokens = list(self._instruments.tokens_for(symbols).values())

    def start(self, threaded: bool = True) -> None:
        # KiteTicker connections support up to 3,000 instruments each.
        self.ticker.connect(threaded=threaded)

    def stop(self) -> None:
        self.ticker.close()

    # --- KiteTicker callbacks ---
    def _handle_connect(self, ws, response) -> None:  # noqa: ANN001
        if not self._tokens:
            return
        ws.subscribe(self._tokens)
        ws.set_mode(ws.MODE_FULL, self._tokens)
        log.info("subscribed to %d instruments", len(self._tokens))

    def _handle_ticks(self, ws, ticks) -> None:  # noqa: ANN001
        for raw in ticks:
            normalized = self._normalize(raw)
            if normalized is not None:
                self._on_tick(normalized)

    def _handle_close(self, ws, code, reason) -> None:  # noqa: ANN001
        log.warning("ticker closed (%s): %s", code, reason)

    def _handle_error(self, ws, code, reason) -> None:  # noqa: ANN001
        log.error("ticker error (%s): %s", code, reason)

    def _normalize(self, raw: dict) -> dict | None:
        token = raw.get("instrument_token")
        symbol = self._instruments.symbol_for(token) if token is not None else None
        ltp = raw.get("last_price")
        if symbol is None or ltp is None:
            return None
        ohlc = raw.get("ohlc") or {}
        return {
            "instrument": symbol,
            "ltp": ltp,
            "prev_close": ohlc.get("close"),
            "day_open": ohlc.get("open"),
        }
