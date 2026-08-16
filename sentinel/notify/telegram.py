"""Telegram notifier — posts alert messages to a chat via the Bot API."""

from __future__ import annotations

import logging

import httpx

from .base import Notifier

log = logging.getLogger(__name__)


class TelegramNotifier(Notifier):
    def __init__(self, bot_token: str, chat_id: str, timeout: float = 10.0) -> None:
        self._url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        self._chat_id = chat_id
        self._timeout = timeout

    async def send(self, message: str) -> None:
        payload = {
            "chat_id": self._chat_id,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(self._url, json=payload)
            if resp.status_code != 200:
                log.error("Telegram send failed (%s): %s", resp.status_code, resp.text)
                resp.raise_for_status()
