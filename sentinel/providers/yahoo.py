"""Free market data via Yahoo Finance (``yfinance``).

Polls quotes on an interval (no streaming). Data for Indian exchanges is
delayed (~15 min), which is fine for swing/EOD-style alerts. ``yfinance`` is an
unofficial client, so we fail soft: a bad fetch for one symbol is logged and
skipped, never crashing the loop.
"""

from __future__ import annotations

import logging
import threading

from .base import MarketDataProvider, TickCallback
from .symbols import to_yahoo

log = logging.getLogger(__name__)


def _num(fast_info, name: str) -> float | None:
    try:
        value = getattr(fast_info, name)
    except Exception:  # noqa: BLE001 - FastInfo can raise on missing fields
        return None
    return float(value) if value is not None else None


class YahooProvider(MarketDataProvider):
    def __init__(self, poll_interval: int = 60) -> None:
        self._interval = max(15, int(poll_interval))  # be polite to Yahoo
        self._symbols: list[str] = []
        self._on_tick: TickCallback | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def start(self, symbols: list[str], on_tick: TickCallback) -> None:
        self._symbols = list(symbols)
        self._on_tick = on_tick
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="yahoo-poller", daemon=True)
        self._thread.start()
        log.info("yahoo provider polling %d symbol(s) every %ds", len(symbols), self._interval)

    def stop(self) -> None:
        self._stop.set()

    def update_symbols(self, symbols: list[str]) -> None:
        self._symbols = list(symbols)

    def _run(self) -> None:
        import yfinance as yf  # lazy: heavy import, only needed for this provider

        while not self._stop.is_set():
            self._poll_once(yf)
            self._stop.wait(self._interval)

    def _poll_once(self, yf) -> None:  # noqa: ANN001 - yf injected for testability
        if self._on_tick is None:
            return
        for symbol in list(self._symbols):
            ysym = to_yahoo(symbol)
            try:
                fast_info = yf.Ticker(ysym).fast_info
                ltp = _num(fast_info, "last_price")
            except Exception as exc:  # noqa: BLE001
                log.warning("yahoo fetch failed for %s (%s): %s", symbol, ysym, exc)
                continue
            if ltp is None:
                continue
            self._on_tick(
                {
                    "instrument": symbol,
                    "ltp": ltp,
                    "prev_close": _num(fast_info, "previous_close"),
                    "day_open": _num(fast_info, "open"),
                }
            )
