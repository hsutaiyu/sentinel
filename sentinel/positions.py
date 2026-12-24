"""Position tracking: auto-track entries and trail stops per the setup sheets.

v2 behavior: when an entry detector fires, we open a position (assume the setup
was taken) and, each day, check it against the sheet's exit/trailing rules:

- IPO base: trail the stop up along the N-day EMA; exit if the close falls back
  inside the base (below the pivot).
- Darvas box: when a new higher box forms, move the stop up to the new box floor;
  exit if price trades through the stop.

Positions persist in ``state/positions.yaml`` (git-backed). To drop a position
you didn't actually take, delete its entry from that file.
"""

from __future__ import annotations

import logging
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

from .paper import DEFAULT_ALLOCATION, size_position
from .strategies import DARVAS_DEFAULTS, Trigger, _ema, _find_box

log = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")

# Only announce an IPO stop raise once it moves up by at least this much,
# so a daily EMA tick doesn't spam the group.
MIN_STOP_RAISE_PCT = 0.5


def _r(value: float | None) -> float | None:
    """Round stored prices to 2 decimals so YAML avoids float32 noise."""
    return None if value is None else round(float(value), 2)


@dataclass
class Position:
    symbol: str
    setup: str  # "ipo_base" | "darvas"
    entered_on: date
    entry_price: float
    stop: float
    status: str = "open"  # open | exited
    exited_on: date | None = None
    exit_reason: str = ""
    # paper trading context
    qty: int = 0
    exit_price: float | None = None
    last_price: float | None = None
    note: str = ""  # optional thesis / rationale (used by AI trader)
    # darvas context
    box_top: float | None = None
    box_bottom: float | None = None
    # ipo context
    base_top: float | None = None  # pivot at entry
    listed_on: date | None = None
    trail_ema: int = 20

    @property
    def key(self) -> tuple[str, str]:
        return (self.symbol, self.setup)


def load_positions(state_dir: str) -> list[Position]:
    path = Path(state_dir) / "positions.yaml"
    if not path.exists():
        return []
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except Exception as exc:  # noqa: BLE001
        log.error("bad positions state %s (%s) — treating as empty", path, exc)
        return []
    positions: list[Position] = []
    for p in data.get("positions") or []:
        try:
            positions.append(Position(**p))
        except Exception:
            log.exception("skipping malformed position %r", p)
    return positions


def load_last_candle_date(state_dir: str) -> date | None:
    """Return the most recent trading session date already processed, if recorded."""
    path = Path(state_dir) / "positions.yaml"
    if not path.exists():
        return None
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except Exception:  # noqa: BLE001
        return None
    val = data.get("last_candle_date")
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    return None


def save_positions(
    state_dir: str,
    positions: list[Position],
    last_candle_date: date | None = None,
) -> None:
    """Atomically write ``positions.yaml`` via a sibling temp file + rename."""
    path = Path(state_dir) / "positions.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {}
    if last_candle_date is not None:
        payload["last_candle_date"] = last_candle_date
    payload["positions"] = [asdict(p) for p in positions]
    content = yaml.safe_dump(payload, sort_keys=False, default_flow_style=False)
    fd, tmp_name = tempfile.mkstemp(prefix=".positions.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def open_positions_from_entries(
    triggers: list[Trigger],
    positions: list[Position],
    listed_on_by_symbol: dict[str, date] | None = None,
    today: date | None = None,
    trail_ema: int = 20,
    paper_allocation: float = DEFAULT_ALLOCATION,
    fresh_trail_ema: int = 10,
) -> list[Trigger]:
    """Open a position for each entry trigger that isn't already open.

    Initial stop per the sheet:
    - Fresh IPO: breakout-day low (fast 10-day EMA trail).
    - IPO base: breakout-day low (20-day EMA trail).
    - Darvas: box top (tight stop; the box bottom is the wider option).

    Returns the subset of ``triggers`` that actually opened a new position, so
    the caller only alerts on fresh breakouts (dedupe via position state).
    """
    listed_on_by_symbol = listed_on_by_symbol or {}
    today = today or datetime.now(IST).date()
    existing = {p.key for p in positions if p.status == "open"}
    opened: list[Trigger] = []
    for t in triggers:
        if t.meta.get("conviction") == "watch":
            continue
        if (t.symbol, t.setup) in existing:
            continue
        m = t.meta
        if t.setup in ("ipo_base", "fresh_ipo"):
            close = _r(float(m.get("close", 0.0))) or 0.0
            ema_period = fresh_trail_ema if t.setup == "fresh_ipo" else trail_ema
            positions.append(
                Position(
                    symbol=t.symbol,
                    setup=t.setup,
                    entered_on=today,
                    entry_price=close,
                    stop=_r(m.get("stop", close)) or 0.0,
                    qty=size_position(close, paper_allocation),
                    last_price=close,
                    box_bottom=_r(m.get("box_bottom")),
                    base_top=_r(m.get("pivot")),
                    listed_on=listed_on_by_symbol.get(t.symbol),
                    trail_ema=ema_period,
                )
            )
        elif t.setup == "darvas":
            close = _r(float(m.get("close", 0.0))) or 0.0
            positions.append(
                Position(
                    symbol=t.symbol,
                    setup=t.setup,
                    entered_on=today,
                    entry_price=close,
                    stop=_r(m.get("box_top", 0.0)) or 0.0,
                    qty=size_position(close, paper_allocation),
                    last_price=close,
                    box_top=_r(m.get("box_top")),
                    box_bottom=_r(m.get("box_bottom")),
                )
            )
        else:
            continue
        existing.add((t.symbol, t.setup))
        opened.append(t)
    log.info("opened %d new position(s)", len(opened))
    return opened


def check_positions(
    positions: list[Position],
    candles: dict[str, list[dict]],
    today: date | None = None,
    darvas_params: dict[str, Any] | None = None,
) -> list[dict]:
    """Evaluate trailing/exit rules for open positions.

    Returns a list of action dicts (``kind`` in {"stop_raised", "exit"}) and
    mutates ``positions`` in place (raising stops, marking exits).
    """
    today = today or datetime.now(IST).date()
    dp = {**DARVAS_DEFAULTS, **(darvas_params or {})}
    hold_sessions = int(dp["hold_sessions"])
    box_lookback = int(dp["box_lookback"])

    actions: list[dict] = []
    for p in positions:
        if p.status != "open":
            continue
        bars = candles.get(p.symbol)
        if not bars:
            continue
        # No new candle since entry -> nothing to evaluate yet.
        if bars[-1]["date"] <= p.entered_on:
            continue
        if p.setup == "darvas":
            actions.extend(_check_darvas(p, bars, hold_sessions=hold_sessions, box_lookback=box_lookback))
        elif p.setup in ("ipo_base", "fresh_ipo"):
            actions.extend(_check_ipo(p, bars))
    return actions


def _stop_fill_price(last: dict, stop: float) -> float:
    """Realistic simulated stop fill: gap-downs fill at open, intraday breaches at stop."""
    open_price = float(last.get("open", stop))
    return _r(min(open_price, stop)) or round(stop, 2)


def _check_darvas(
    p: Position,
    bars: list[dict],
    hold_sessions: int = DARVAS_DEFAULTS["hold_sessions"],
    box_lookback: int = DARVAS_DEFAULTS["box_lookback"],
) -> list[dict]:
    actions: list[dict] = []
    last = bars[-1]
    p.last_price = _r(last["close"])

    # 1. Check stop-out FIRST against the existing stop (before raising it for tomorrow).
    if last["low"] < p.stop or last["close"] < p.stop:
        p.status = "exited"
        p.exited_on = last["date"]
        p.exit_reason = "stopped out"
        p.exit_price = _stop_fill_price(last, p.stop)
        actions.append({"kind": "exit", "position": p})
        return actions

    # 2. Still open -> if a new higher box formed, move tomorrow's stop to its floor.
    box = _find_box(bars, hold_sessions, box_lookback)
    if box and p.box_top is not None and box[0] > p.box_top and box[1] > p.stop:
        p.stop = _r(box[1]) or p.stop
        p.box_top, p.box_bottom = _r(box[0]), _r(box[1])
        actions.append({"kind": "stop_raised", "position": p})
    return actions


def _check_ipo(p: Position, bars: list[dict]) -> list[dict]:
    actions: list[dict] = []
    last = bars[-1]
    p.last_price = _r(last["close"])

    # 1. Check exits FIRST against the existing stop & base pivot (no same-bar look-ahead).
    if p.base_top is not None and last["close"] < p.base_top:
        p.status = "exited"
        p.exited_on = last["date"]
        p.exit_reason = "closed back inside base"
        p.exit_price = _r(last["close"])
        actions.append({"kind": "exit", "position": p})
        return actions
    if last["low"] < p.stop or last["close"] < p.stop:
        p.status = "exited"
        p.exited_on = last["date"]
        p.exit_reason = "stopped out"
        p.exit_price = _stop_fill_price(last, p.stop)
        actions.append({"kind": "exit", "position": p})
        return actions

    # 2. Still open -> trail tomorrow's stop up along the EMA (never lower).
    closes = [c["close"] for c in bars]
    ema = _ema(closes, p.trail_ema)
    if ema is None:
        return actions
    new_stop = _r(ema)
    if new_stop is not None and new_stop > p.stop:
        should_announce = _pct_raise(p.stop, new_stop) >= MIN_STOP_RAISE_PCT
        p.stop = new_stop
        if should_announce:
            actions.append({"kind": "stop_raised", "position": p})
    return actions


def _pct_raise(old: float, new: float) -> float:
    if old <= 0:
        return float("inf")
    return (new - old) / old * 100
