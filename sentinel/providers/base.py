"""Provider interface. Implementations push normalized ticks to ``on_tick``."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable

# A tick is: {"instrument": "NSE:INFY", "ltp": float,
#             "prev_close": float | None, "day_open": float | None}
TickCallback = Callable[[dict], None]


class MarketDataProvider(ABC):
    @abstractmethod
    def start(self, symbols: list[str], on_tick: TickCallback) -> None:
        """Begin delivering ticks for ``symbols`` to ``on_tick``. Non-blocking."""

    @abstractmethod
    def stop(self) -> None:
        """Stop delivering ticks and release resources."""

    def update_symbols(self, symbols: list[str]) -> None:
        """Optional: change the watched set while running. Default: no-op."""
