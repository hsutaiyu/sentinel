"""One-shot EOD runner.

Run once a day (after market close) via GitHub Actions: compute the universe,
download fresh daily candles, run entry detectors, update/check positions, and
send friendly alerts + a digest to the Telegram group.

Usage:
    python -m sentinel             # full run (universe + scan + positions + alerts)
    python -m sentinel --no-send   # dry run: compute everything, persist state, send nothing
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from . import alerts
from .candles import download_candles
from .config import settings
from .notify import TelegramNotifier
from .positions import check_positions, load_positions, open_positions_from_entries, save_positions
from .strategies import load_strategy_configs, run_strategy_scan
from .universe import load_scan_lists

log = logging.getLogger("sentinel")
IST = ZoneInfo("Asia/Kolkata")


async def _send_all(notifier: TelegramNotifier, messages: list[str]) -> None:
    for m in messages:
        try:
            await notifier.send(m)
        except Exception as exc:  # noqa: BLE001
            log.error("send failed: %s", exc)


def _run(send: bool) -> list[str]:
    today = datetime.now(IST).date()
    log.info("sentinel run start — %s", today)

    # 1. Universe (recent listings: both setups share the 90-120d watchlist).
    scan_lists = load_scan_lists(settings.state_dir, today=today)
    ipo_symbols, ipo_listed = scan_lists["ipo_base"]
    darvas_symbols, darvas_listed = scan_lists["darvas"]
    ipo_listed = {**ipo_listed, **darvas_listed}  # listing dates for every scanned symbol

    # Open positions still need candles even after their stock drops out of the
    # watchlist (e.g. it ages past the window) so the tracker keeps managing them.
    positions = load_positions(settings.state_dir)
    tracked = [p.symbol for p in positions if p.status == "open"]
    all_symbols = sorted(set(ipo_symbols + darvas_symbols) | set(tracked))
    log.info("scan universe: %d IPO + %d darvas + %d tracked = %d total",
             len(ipo_symbols), len(darvas_symbols), len(tracked), len(all_symbols))

    # 2. Fresh candles.
    candles = download_candles(all_symbols)

    # 3. Entry scan.
    configs = load_strategy_configs(settings.rules_dir)
    ipo_params = next((c.params for c in configs if c.strategy == "ipo_base_breakout"), {})
    trail_ema = int(ipo_params.get("trail_ema", 20))
    triggers = run_strategy_scan(
        configs,
        {"ipo_base": ipo_symbols, "darvas": darvas_symbols},
        candles,
        ipo_listed,
        today=today,
    )

    # 4. Positions: open new entries, then check open positions for trailing/exits.
    opened = open_positions_from_entries(triggers, positions, ipo_listed, today, trail_ema)
    actions = check_positions(positions, candles, today=today)
    save_positions(settings.state_dir, positions)

    # 5. Build messages.
    messages: list[str] = []
    for t in opened:
        messages.append(alerts.entry(t))
    for a in actions:
        messages.append(alerts.position_action(a))
    open_count = sum(1 for p in positions if p.status == "open")
    raised = sum(1 for a in actions if a["kind"] == "stop_raised")
    exited = sum(1 for a in actions if a["kind"] == "exit")
    messages.append(alerts.digest(today, len(opened), raised, exited, open_count))

    # 6. Send (or dry-run log).
    if send:
        if not settings.telegram_configured:
            log.error("telegram not configured — nothing sent (set SENTINEL_TELEGRAM_*)")
        else:
            notifier = TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id)
            asyncio.run(_send_all(notifier, messages))
    else:
        for m in messages:
            log.info("DRY RUN would send: %s", m)

    log.info("sentinel run complete — %d message(s)", len(messages))
    return messages


def main() -> None:
    parser = argparse.ArgumentParser(description="Sentinel daily EOD watcher")
    parser.add_argument("--no-send", action="store_true", help="compute + persist state but send nothing")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs full request URLs (which embed the Telegram bot token) at INFO —
    # keep those quiet so secrets never appear in logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    # yfinance logs a noisy ERROR per "no data" symbol (illiquid SME names) — our own
    # code already logs a summary for these, so silence yfinance's internal logging.
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    _run(send=not args.no_send)


if __name__ == "__main__":
    main()
