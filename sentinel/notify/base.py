"""Notifier interface. Swap implementations (Telegram, ntfy, Web Push) freely."""

from __future__ import annotations

from abc import ABC, abstractmethod


class Notifier(ABC):
    """Delivers a single alert message to a channel."""

    @abstractmethod
    async def send(self, message: str) -> None:
        """Deliver ``message``. Implementations should not raise on transient
        failures that they can reasonably swallow/log; the caller treats a raised
        exception as a hard delivery failure."""
        raise NotImplementedError
