"""Kite session/auth.

Kite access tokens expire every trading day, and minting a new one requires an
interactive login (login URL -> request_token -> access_token). This module wraps
that flow and persists the day's token to ``kite_session.json``.

Morning flow:
  1. Dashboard shows ``login_url()`` -> user logs in on Kite.
  2. Kite redirects back with ``request_token``.
  3. ``exchange_token(request_token)`` mints & stores the access token.
"""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

from kiteconnect import KiteConnect

log = logging.getLogger(__name__)

_TOKEN_FILE = Path("kite_session.json")


class KiteSession:
    def __init__(self, api_key: str, api_secret: str, token_file: Path = _TOKEN_FILE) -> None:
        self._api_key = api_key
        self._api_secret = api_secret
        self._token_file = token_file
        self.kite = KiteConnect(api_key=api_key)
        self._access_token: str | None = None
        self._load_cached_token()

    # --- login flow ---
    def login_url(self) -> str:
        return self.kite.login_url()

    def exchange_token(self, request_token: str) -> str:
        data = self.kite.generate_session(request_token, api_secret=self._api_secret)
        token = data["access_token"]
        self._set_token(token)
        self._save_token(token)
        log.info("Kite session established for %s", date.today().isoformat())
        return token

    # --- state ---
    @property
    def is_authenticated(self) -> bool:
        return self._access_token is not None

    @property
    def access_token(self) -> str | None:
        return self._access_token

    def _set_token(self, token: str) -> None:
        self._access_token = token
        self.kite.set_access_token(token)

    # --- persistence (valid only for the trading day it was minted) ---
    def _save_token(self, token: str) -> None:
        self._token_file.write_text(
            json.dumps({"date": date.today().isoformat(), "access_token": token})
        )

    def _load_cached_token(self) -> None:
        if not self._token_file.exists():
            return
        try:
            data = json.loads(self._token_file.read_text())
        except (json.JSONDecodeError, OSError):
            return
        if data.get("date") == date.today().isoformat() and data.get("access_token"):
            self._set_token(data["access_token"])
            log.info("reusing cached Kite token for today")
