"""Notification delivery. Telegram is the channel in v2."""

from .base import Notifier
from .telegram import TelegramNotifier

__all__ = ["Notifier", "TelegramNotifier"]
