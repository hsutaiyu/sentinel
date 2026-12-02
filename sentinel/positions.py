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
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from .strategies import DARVAS_DEFAULTS, Trigger, _ema, _find_box

log = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")

# Only announce an IPO stop raise once it moves up by at least this much,
# so a daily EMA tick doesn't spam the group.
MIN_STOP_RAISE_PCT = 0.5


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


def save_positions(state_dir: str, positions: list[Position]) -> None:
    path = Path(state_dir) / "positions.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"positions": [asdict(p) for p in positions]}
    path.write_text(yaml.safe_dump(payload, sort_keys=False, default_flow_style=False))


def open_positions_from_entries(
    triggers: list[Trigger],
    positions: list[Position],
    listed_on_by_symbol: dict[str, date] | None = None,
    today: date | None = None,
    trail_ema: int = 20,
) -> list[Trigger]:
    """Open a position for each entry trigger that isn't already open.

    Initial stop per the sheet:
    - IPO: breakout-day low.
    - Darvas: box top (tight stop; the box bottom is the wider option).

    Returns the subset of ``triggers`` that actually opened a new position, so
    the caller only alerts on fresh breakouts (dedupe via position state).
    """
    listed_on_by_symbol = listed_on_by_symbol or {}
    today = today or datetime.now(IST).date()
    existing = {p.key for p in positions if p.status == "open"}
    opened: list[Trigger] = []
    for t in triggers:
        if (t.symbol, t.setup) in existing:
            continue
        m = t.meta
        if t.setup == "ipo_base":
            positions.append(
                Position(
                    symbol=t.symbol,
                    setup=t.setup,
                    entered_on=today,
                    entry_price=m.get("close", 0.0),
                    stop=m.get("stop", m.get("close", 0.0)),
                    base_top=m.get("pivot"),
                    listed_on=listed_on_by_symbol.get(t.symbol),
                    trail_ema=trail_ema,
                )
            )
        elif t.setup == "darvas":
            positions.append(
                Position(
                    symbol=t.symbol,
                    setup=t.setup,
                    entered_on=today,
                    entry_price=m.get("close", 0.0),
                    stop=m.get("box_top", 0.0),
                    box_top=m.get("box_top"),
                    box_bottom=m.get("box_bottom"),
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
) -> list[dict]:
    """Evaluate trailing/exit rules for open positions.

    Returns a list of action dicts (``kind`` in {"stop_raised", "exit"}) and
    mutates ``positions`` in place (raising stops, marking exits).
    """
    today = today or datetime.now(IST).date()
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
            actions.extend(_check_darvas(p, bars))
        elif p.setup == "ipo_base":
            actions.extend(_check_ipo(p, bars))
    return actions


def _check_darvas(p: Position, bars: list[dict]) -> list[dict]:
    actions: list[dict] = []
    last = bars[-1]

    # New higher box -> move stop to the new box floor (never lower).
    box = _find_box(bars, DARVAS_DEFAULTS["hold_sessions"], DARVAS_DEFAULTS["box_lookback"])
    if box and p.box_top is not None and box[0] > p.box_top and box[1] > p.stop:
        p.stop = box[1]
        p.box_top, p.box_bottom = box
        actions.append({"kind": "stop_raised", "position": p})

    # Stopped out: price traded through the stop.
    if last["low"] < p.stop or last["close"] < p.stop:
        p.status = "exited"
        p.exited_on = last["date"]
        p.exit_reason = "stopped out"
        actions.append({"kind": "exit", "position": p})
    return actions


def _check_ipo(p: Position, bars: list[dict]) -> list[dict]:
    actions: list[dict] = []
    last = bars[-1]
    closes = [c["close"] for c in bars]

    # Trail the stop up along the EMA (never lower).
    ema = _ema(closes, p.trail_ema)
    if ema > p.stop and _pct_raise(p.stop, ema) >= MIN_STOP_RAISE_PCT:
        p.stop = ema
        actions.append({"kind": "stop_raised", "position": p})
    elif ema > p.stop:
        p.stop = ema  # still ratchet up silently if below the announce threshold

    # Exit: close back inside the base (below the pivot).
    if p.base_top is not None and last["close"] < p.base_top:
        p.status = "exited"
        p.exited_on = last["date"]
        p.exit_reason = "closed back inside base"
        actions.append({"kind": "exit", "position": p})
    # Stopped out: price traded through the stop.
    elif last["low"] < p.stop or last["close"] < p.stop:
        p.status = "exited"
        p.exited_on = last["date"]
        p.exit_reason = "stopped out"
        actions.append({"kind": "exit", "position": p})
    return actions


def _pct_raise(old: float, new: float) -> float:
    if old <= 0:
        return float("inf")
    return (new - old) / old * 100
