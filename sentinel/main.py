"""One-shot EOD runner.

Run once a day (after market close) via GitHub Actions: compute the universe,
download fresh daily candles, run entry detectors, update/check positions, and
send friendly alerts + a digest to the Telegram group.

Usage:
    python -m sentinel             # full run (universe + scan + positions + alerts)
    python -m sentinel --no-send   # dry run: compute everything, persist state, print messages without sending
    python -m sentinel --scorecard # print/send the paper-trading scorecard from state/
    python -m sentinel --doctor    # verify config, rules, state, and upstream reachability
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import alerts
from .ai_trader import load_ai_positions, run_ai_trader, save_ai_positions
from .candles import download_candles
from .config import settings
from .notify import TelegramNotifier
from .paper import DEFAULT_ALLOCATION, DEFAULT_CAPITAL, PaperSummary, summarize_portfolio
from .positions import (
    check_positions,
    load_last_candle_date,
    load_positions,
    open_positions_from_entries,
    save_positions,
)
from .strategies import (
    DARVAS_DEFAULTS,
    FRESH_IPO_DEFAULTS,
    IPO_DEFAULTS,
    STRATEGY_SETUPS,
    StrategyConfig,
    load_strategy_configs,
    run_strategy_scan,
)
from .universe import fetch_listings, load_scan_lists
from .watches import check_watches, load_watches, register_watches, save_watches

log = logging.getLogger("sentinel")
IST = ZoneInfo("Asia/Kolkata")


async def _send_all(notifier: TelegramNotifier, messages: list[str]) -> bool:
    ok = True
    for m in messages:
        try:
            await notifier.send(m)
        except Exception as exc:  # noqa: BLE001
            log.error("send failed: %s", exc)
            ok = False
    return ok


def _age_windows_from_configs(configs: list[StrategyConfig]) -> dict[str, tuple[int, int]]:
    """Extract per-setup listing age windows from loaded strategy YAML configs."""
    defaults = {
        "fresh_ipo": FRESH_IPO_DEFAULTS,
        "ipo_base": IPO_DEFAULTS,
        "darvas": DARVAS_DEFAULTS,
    }
    windows: dict[str, tuple[int, int]] = {}
    for cfg in configs:
        setup = STRATEGY_SETUPS.get(cfg.strategy)
        if not setup or setup not in defaults:
            continue
        d = defaults[setup]
        min_age = int(cfg.params.get("min_listing_age_days", d["min_listing_age_days"]))
        max_age = int(cfg.params.get("max_listing_age_days", d["max_listing_age_days"]))
        windows[setup] = (min_age, max_age)
    return windows


def _latest_candle_date(candles: dict[str, list[dict]]) -> date | None:
    latest: date | None = None
    for bars in candles.values():
        if not bars:
            continue
        bar_date = bars[-1]["date"]
        if latest is None or bar_date > latest:
            latest = bar_date
    return latest


def _run(
    send: bool,
    today: date | None = None,
    *,
    force: bool = False,
    no_ai: bool = False,
) -> list[str]:
    now_ist = datetime.now(IST)
    today = today or now_ist.date()
    log.info("sentinel run start — %s", today)

    # 1. Load strategy configs first so universe age windows & position rules match YAML.
    configs = load_strategy_configs(settings.rules_dir)
    age_windows = _age_windows_from_configs(configs)
    fresh_params = next((c.params for c in configs if c.strategy == "fresh_ipo_box"), {})
    ipo_params = next((c.params for c in configs if c.strategy == "ipo_base_breakout"), {})
    darvas_params = next((c.params for c in configs if c.strategy == "darvas_box"), {})
    fresh_trail_ema = int(fresh_params.get("trail_ema", FRESH_IPO_DEFAULTS["trail_ema"]))
    fresh_vol_mult = float(fresh_params.get("volume_mult", FRESH_IPO_DEFAULTS["volume_mult"]))
    trail_ema = int(ipo_params.get("trail_ema", 20))

    # 2. Universe (recent listings per configured age windows + manual overrides).
    scan_lists = load_scan_lists(settings.state_dir, today=today, age_windows=age_windows)
    nse_ok = getattr(scan_lists, "nse_ok", True)
    manual_adds = getattr(scan_lists, "manual_adds", None)
    fresh_symbols, fresh_listed = scan_lists.get("fresh_ipo", ([], {}))
    ipo_symbols, ipo_listed = scan_lists["ipo_base"]
    darvas_symbols, darvas_listed = scan_lists["darvas"]
    ipo_listed = {**fresh_listed, **ipo_listed, **darvas_listed}  # listing dates for every scanned symbol

    # Open positions (mechanical + AI) and active watches still need candles even
    # after their stock ages out of the watchlist.
    positions = load_positions(settings.state_dir)
    ai_positions = load_ai_positions(settings.state_dir)
    watches = load_watches(settings.state_dir)
    last_seen = load_last_candle_date(settings.state_dir)
    tracked = [p.symbol for p in positions if p.status == "open"]
    ai_tracked = [p.symbol for p in ai_positions if p.status == "open"]
    watched_symbols = [w.symbol for w in watches]
    watchlist_symbols = sorted(set(fresh_symbols + ipo_symbols + darvas_symbols))
    all_symbols = sorted(set(watchlist_symbols) | set(tracked) | set(ai_tracked) | set(watched_symbols))
    log.info(
        "scan universe: %d fresh_ipo + %d IPO + %d darvas + %d tracked + %d watched + %d AI = %d total",
        len(fresh_symbols),
        len(ipo_symbols),
        len(darvas_symbols),
        len(tracked),
        len(watched_symbols),
        len(ai_tracked),
        len(all_symbols),
    )

    # 3. Fresh candles.
    candles = download_candles(all_symbols)

    # Holiday & duplicate-run guard: skip if we already processed this trading
    # session's candles (or on a first run after 15:00 IST with only yesterday's
    # bars), while still allowing GitHub Actions crons delayed past midnight IST.
    latest_date = _latest_candle_date(candles)
    if not force and latest_date is not None:
        if last_seen is not None and latest_date <= last_seen:
            log.info(
                "already processed candles through %s (latest %s — holiday or duplicate run); skipping",
                last_seen,
                latest_date,
            )
            return []
        if last_seen is None and latest_date < today and now_ist.hour >= 15:
            log.info(
                "no candles for %s (latest %s — market holiday or data not settled); skipping scan",
                today,
                latest_date,
            )
            return []

    scan_day = latest_date or today

    # 4. Entry scan + retest watch checks.
    raw_triggers = run_strategy_scan(
        configs,
        {"fresh_ipo": fresh_symbols, "ipo_base": ipo_symbols, "darvas": darvas_symbols},
        candles,
        ipo_listed,
        today=scan_day,
        manual_symbols_by_setup=manual_adds,
    )
    watches, retest_triggers = check_watches(watches, candles, today=scan_day, volume_mult=fresh_vol_mult)
    triggers = [t for t in raw_triggers if t.meta.get("conviction") != "watch"] + retest_triggers
    watch_candidates = [t for t in raw_triggers if t.meta.get("conviction") == "watch"]

    # 5. Positions: open new entries, register new watches, then check open positions.
    paper_capital = float(getattr(settings, "paper_capital", DEFAULT_CAPITAL))
    paper_allocation = float(getattr(settings, "paper_allocation", DEFAULT_ALLOCATION))
    opened = open_positions_from_entries(
        triggers,
        positions,
        ipo_listed,
        scan_day,
        trail_ema,
        paper_allocation=paper_allocation,
        fresh_trail_ema=fresh_trail_ema,
    )
    open_keys = {p.key for p in positions if p.status == "open"}
    new_watches = register_watches(watch_candidates, watches, open_keys, scan_day)
    actions = check_positions(positions, candles, today=scan_day, darvas_params=darvas_params)
    save_positions(settings.state_dir, positions, last_candle_date=latest_date or last_seen)
    if watches or (Path(settings.state_dir) / "watches.yaml").exists():
        save_watches(settings.state_dir, watches)

    # 6. Build messages (surface degraded upstream fetches instead of hiding them).
    warnings: list[str] = []
    if not nse_ok:
        warnings.append("couldn't fetch NSE listings today — watchlist may be incomplete")
    if all_symbols and not candles and not triggers:
        warnings.append("couldn't download market candles today")
    warning_text = "; ".join(warnings) if warnings else None

    paper = summarize_portfolio(
        positions,
        candles,
        as_of=scan_day,
        starting_capital=paper_capital,
        allocation=paper_allocation,
    )

    # 6b. DeepSeek AI Trader experiment (isolated virtual portfolio, hard 5-min deadline).
    ai_messages: list[str] = []
    ai_paper: PaperSummary | None = None
    deepseek_configured = bool(getattr(settings, "deepseek_configured", False))
    if deepseek_configured and not no_ai and candles:
        try:
            ai_run = run_ai_trader(
                api_key=settings.deepseek_api_key,
                base_url=getattr(settings, "deepseek_base_url", "https://api.deepseek.com"),
                model=getattr(settings, "deepseek_model", "deepseek-flash"),
                time_budget_seconds=float(getattr(settings, "ai_time_budget_seconds", 300)),
                watchlist_symbols=watchlist_symbols,
                candles=candles,
                listed_on_by_symbol=ipo_listed,
                deterministic_triggers=triggers,
                positions=ai_positions,
                scan_day=scan_day,
                starting_capital=paper_capital,
                allocation=paper_allocation,
            )
            save_ai_positions(settings.state_dir, ai_positions)
            ai_paper = summarize_portfolio(
                ai_positions,
                candles,
                as_of=scan_day,
                starting_capital=paper_capital,
                allocation=paper_allocation,
            )
            for pos in ai_run.opened:
                ai_messages.append(alerts.ai_entry(pos))
            for act in ai_run.actions:
                ai_messages.append(alerts.ai_position_action(act, paper_allocation=paper_allocation))
            if ai_run.market_note or ai_run.timed_out:
                ai_messages.append(
                    alerts.ai_desk_note(
                        ai_run.market_note,
                        ai_run.elapsed_seconds,
                        ai_run.tool_calls,
                        timed_out=ai_run.timed_out,
                        ai_paper=ai_paper,
                    )
                )
        except Exception:
            log.exception("DeepSeek AI trader failed — deterministic run unaffected")
    elif ai_positions:
        ai_paper = summarize_portfolio(
            ai_positions,
            candles,
            as_of=scan_day,
            starting_capital=paper_capital,
            allocation=paper_allocation,
        )

    messages: list[str] = []
    for t in opened:
        messages.append(alerts.entry(t, paper_allocation=paper_allocation))
    for w in new_watches:
        messages.append(alerts.watch(w))
    for a in actions:
        messages.append(alerts.position_action(a, paper_allocation=paper_allocation))
    messages.extend(ai_messages)
    open_count = sum(1 for p in positions if p.status == "open")
    raised = sum(1 for a in actions if a["kind"] == "stop_raised")
    exited = sum(1 for a in actions if a["kind"] == "exit")
    messages.append(
        alerts.digest(
            scan_day,
            len(opened),
            raised,
            exited,
            open_count,
            warning=warning_text,
            paper=paper,
            watched=len(new_watches),
        )
    )
    # Every Friday, include the weekly paper-trading report card (with AI head-to-head).
    if scan_day.weekday() == 4 and (paper.open_count or paper.closed_count or (ai_paper and (ai_paper.open_count or ai_paper.closed_count))):
        messages.append(alerts.weekly_scorecard(scan_day, paper, ai_paper=ai_paper))

    # 7. Send (or dry-run print to stdout).
    if send:
        if not settings.telegram_configured:
            log.error("telegram not configured — nothing sent (set SENTINEL_TELEGRAM_*)")
        else:
            notifier = TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id)
            asyncio.run(_send_all(notifier, messages))
    else:
        for i, m in enumerate(messages):
            if i:
                print("\n" + "─" * 48 + "\n")
            print(m)

    log.info("sentinel run complete — %d message(s)", len(messages))
    return messages


def _scorecard(send: bool) -> str:
    """Build (and optionally send) the current paper-trading scorecard from state/."""
    today = datetime.now(IST).date()
    positions = load_positions(settings.state_dir)
    ai_positions = load_ai_positions(settings.state_dir)
    paper_capital = float(getattr(settings, "paper_capital", DEFAULT_CAPITAL))
    paper_allocation = float(getattr(settings, "paper_allocation", DEFAULT_ALLOCATION))
    summary = summarize_portfolio(
        positions,
        as_of=today,
        starting_capital=paper_capital,
        allocation=paper_allocation,
    )
    ai_summary = (
        summarize_portfolio(
            ai_positions,
            as_of=today,
            starting_capital=paper_capital,
            allocation=paper_allocation,
        )
        if ai_positions
        else None
    )
    msg = alerts.weekly_scorecard(today, summary, ai_paper=ai_summary)
    if send:
        if not settings.telegram_configured:
            log.error("telegram not configured — nothing sent (set SENTINEL_TELEGRAM_*)")
        else:
            notifier = TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id)
            asyncio.run(_send_all(notifier, [msg]))
    else:
        print(msg)
    return msg


def _doctor() -> int:
    """Verify local config, rules, state, and upstream data sources (no secrets printed)."""
    ok = True

    def _report(passed: bool, label: str, detail: str) -> None:
        nonlocal ok
        if not passed:
            ok = False
        mark = "✓" if passed else "✗"
        print(f"{mark} {label:<14} {detail}")

    configs = load_strategy_configs(settings.rules_dir)
    _report(bool(configs), "rules", f"{len(configs)} strategy config(s) in {settings.rules_dir}")

    positions = load_positions(settings.state_dir)
    open_n = sum(1 for p in positions if p.status == "open")
    _report(True, "state", f"{len(positions)} position(s) ({open_n} open) in {settings.state_dir}")

    _report(
        settings.telegram_configured,
        "telegram",
        "configured (token redacted)" if settings.telegram_configured else "missing SENTINEL_TELEGRAM_*",
    )

    ai_status = (
        f"configured ({settings.deepseek_model}, {settings.ai_time_budget_seconds}s budget)"
        if settings.deepseek_configured
        else "disabled (optional — set SENTINEL_DEEPSEEK_API_KEY)"
    )
    print(f"ℹ {'deepseek':<14} {ai_status}")

    listings = fetch_listings()
    _report(bool(listings), "nse master", f"{len(listings)} EQ listing(s)" if listings else "fetch failed")

    sample = download_candles(["NSE:INFY"], period="5d")
    bars = sample.get("NSE:INFY") or []
    _report(
        bool(bars),
        "yfinance",
        f"NSE:INFY latest {bars[-1]['date']} close ₹{bars[-1]['close']:.2f}" if bars else "fetch failed",
    )

    return 0 if ok else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Sentinel daily EOD watcher")
    parser.add_argument(
        "--no-send",
        action="store_true",
        help="compute + persist state and print messages to stdout without sending to Telegram",
    )
    parser.add_argument("--no-ai", action="store_true", help="skip the DeepSeek AI trader for this run")
    parser.add_argument("--force", action="store_true", help="run even if latest candle date was already processed")
    parser.add_argument("--scorecard", action="store_true", help="print/send the paper-trading scorecard from state/")
    parser.add_argument("--doctor", action="store_true", help="verify rules, state, Telegram, and data sources")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs full request URLs (which embed the Telegram bot token) at INFO —
    # keep those quiet so secrets never appear in logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    # yfinance logs a noisy ERROR per "no data" symbol (illiquid SME names) — our own
    # code already logs a summary for these, so silence yfinance's internal logging.
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    if args.doctor:
        sys.exit(_doctor())
    if args.scorecard:
        _scorecard(send=not args.no_send)
        return
    _run(send=not args.no_send, force=args.force, no_ai=args.no_ai)


if __name__ == "__main__":
    main()
