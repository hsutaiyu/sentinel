"""Helper to wire up Telegram: discover your chat_id and send a test alert.

Prereqs: create a bot via @BotFather, then put its token in ``.env`` as
``SENTINEL_TELEGRAM_BOT_TOKEN``.

Usage
-----
    # 1. List every chat the bot can currently see (DMs + groups it's in).
    python -m sentinel.notify.telegram_setup chats

    # 2. After setting SENTINEL_TELEGRAM_CHAT_ID in .env, send a test message.
    python -m sentinel.notify.telegram_setup test

Tip: to make a group appear under `chats`, add the bot to the group and send
``/start@your_bot_username`` in it (commands are visible to the bot even with
group privacy mode on). Group chat ids are negative numbers.
"""

from __future__ import annotations

import asyncio
import logging
import sys

import httpx

from ..config import settings
from .telegram import TelegramNotifier

_PLACEHOLDER_TOKEN = "123456:abcdef"
_PLACEHOLDER_CHAT = "-1001234567890"


def _require_token() -> str:
    token = settings.telegram_bot_token
    if not token or token == _PLACEHOLDER_TOKEN:
        sys.exit("SENTINEL_TELEGRAM_BOT_TOKEN is not set — add your real bot token to .env first.")
    return token


def list_chats() -> None:
    token = _require_token()
    # offset=-1 forces the most recent update even if the confirmation pointer has
    # advanced past older ones; include member events so a freshly-added bot shows up.
    resp = httpx.get(
        f"https://api.telegram.org/bot{token}/getUpdates",
        params={"offset": -1, "timeout": 5, "allowed_updates": '["message","my_chat_member"]'},
        timeout=20,
    )
    resp.raise_for_status()
    updates = resp.json().get("result", [])

    seen: dict[int, dict] = {}
    for update in updates:
        carrier = (
            update.get("message")
            or update.get("channel_post")
            or update.get("my_chat_member")
            or {}
        )
        chat = carrier.get("chat")
        if chat and chat["id"] not in seen:
            seen[chat["id"]] = chat

    if not seen:
        print(
            "No chats yet. Message the bot (DM) or add it to a group and send\n"
            "  /start@your_bot_username\n"
            "in that group, then run this again."
        )
        return

    print("Chats the bot can see:\n")
    for chat_id, chat in seen.items():
        label = chat.get("title") or chat.get("username") or chat.get("first_name") or "?"
        print(f"  chat_id={chat_id!s:<16} type={chat.get('type'):<10} {label}")
    print("\nCopy the right one into .env as SENTINEL_TELEGRAM_CHAT_ID.")


def send_test() -> None:
    _require_token()
    if not settings.telegram_chat_id or settings.telegram_chat_id == _PLACEHOLDER_CHAT:
        sys.exit("SENTINEL_TELEGRAM_CHAT_ID is not set — run the `chats` command first.")
    notifier = TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id)
    asyncio.run(notifier.send("✅ <b>Sentinel</b> is wired up. Alerts will arrive here."))
    print(f"Sent a test message to chat {settings.telegram_chat_id}.")


def main() -> None:
    # httpx logs full request URLs (which embed the bot token) at INFO — quiet them.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "chats":
        list_chats()
    elif cmd == "test":
        send_test()
    else:
        sys.exit("usage: python -m sentinel.notify.telegram_setup {chats|test}")


if __name__ == "__main__":
    main()
