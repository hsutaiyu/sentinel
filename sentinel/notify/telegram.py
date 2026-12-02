"""Telegram notifier — posts alert messages to a group chat via the Bot API.

Send-only in v2: the daily batch runner pushes alerts; there is no callback
listener or inline keyboard (those needed an always-on process).
"""

from __future__ import annotations

import logging

import httpx

from .base import Notifier

log = logging.getLogger(__name__)


class TelegramNotifier(Notifier):
    def __init__(self, bot_token: str, chat_id: str, timeout: float = 15.0) -> None:
        self._base = f"https://api.telegram.org/bot{bot_token}"
        self._chat_id = chat_id
        self._timeout = timeout

    async def _post(self, method: str, payload: dict) -> None:
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(f"{self._base}/{method}", json=payload)
            if resp.status_code != 200:
                log.error("Telegram %s failed (%s): %s", method, resp.status_code, resp.text)
                resp.raise_for_status()

    async def send(self, message: str) -> None:
        await self._post(
            "sendMessage",
            {
                "chat_id": self._chat_id,
                "text": message,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
        )
