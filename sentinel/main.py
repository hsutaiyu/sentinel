"""Service entrypoint: web dashboard + (when logged in) streaming + rule engine.

Run with:  python -m sentinel.main
"""

from __future__ import annotations

import asyncio
import logging

import uvicorn
from sqlmodel import select

from .config import settings
from .notify import TelegramNotifier
from .rules import RuleEngine, load_rules
from .rules.engine import Alert
from .storage import AlertLog, WatchlistItem, get_session, init_db
from .web.app import app

log = logging.getLogger("sentinel")


class Sentinel:
    """Wires the rule engine to live ticks and the notifier."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.engine = RuleEngine(load_rules(settings.rules_dir))
        self.notifier = (
            TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id)
            if settings.telegram_configured
            else None
        )
        self.stream = None

    def on_tick(self, tick: dict) -> None:
        """Sync callback invoked from the KiteTicker thread."""
        for alert in self.engine.evaluate(tick):
            self._dispatch(alert)

    def _dispatch(self, alert: Alert) -> None:
        with get_session() as s:
            s.add(
                AlertLog(
                    rule_name=alert.rule_name,
                    symbol=alert.instrument,
                    message=alert.message,
                )
            )
            s.commit()
        log.info("ALERT %s [%s]: %s", alert.rule_name, alert.instrument, alert.message)
        if self.notifier is not None:
            # Hop from the ticker thread onto the asyncio loop to send.
            asyncio.run_coroutine_threadsafe(self._safe_send(alert.message), self.loop)

    async def _safe_send(self, message: str) -> None:
        try:
            await self.notifier.send(message)
        except Exception as exc:  # noqa: BLE001
            log.error("notification delivery failed: %s", exc)

    def start_streaming(self) -> None:
        if not settings.kite_configured:
            log.warning("Kite not configured — running dashboard only (no streaming).")
            return
        from .kite import InstrumentMaster, KiteSession
        from .kite.streaming import TickerStream

        session = KiteSession(settings.kite_api_key, settings.kite_api_secret)
        if not session.is_authenticated:
            log.warning("Kite not logged in for today — open the dashboard and log in, then restart.")
            return

        instruments = InstrumentMaster(session.kite)
        instruments.refresh()
        symbols = self._watchlist_symbols()
        if not symbols:
            log.warning("watchlist is empty — nothing to stream yet.")
        self.stream = TickerStream(
            settings.kite_api_key, session.access_token, instruments, self.on_tick
        )
        self.stream.set_symbols(symbols)
        self.stream.start(threaded=True)
        log.info("streaming started for %d symbol(s)", len(symbols))

    @staticmethod
    def _watchlist_symbols() -> list[str]:
        with get_session() as s:
            return [i.symbol for i in s.exec(select(WatchlistItem)).all()]


async def _run() -> None:
    init_db()
    sentinel = Sentinel(asyncio.get_running_loop())
    sentinel.start_streaming()
    # TODO(phase-5): schedule connect at market open / disconnect at close (IST + holidays).
    config = uvicorn.Config(app, host=settings.host, port=settings.port, log_level="info")
    await uvicorn.Server(config).serve()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    asyncio.run(_run())


if __name__ == "__main__":
    main()
