"""Low-volume breakout watch list & 2nd-leg retest breakout tracker.

When a fresh IPO breaks out of its mini-box on *low* volume (lower-probability
setup), Sentinel records it in ``state/watches.yaml`` with its 1st support level
(the old breakout ceiling). On later days, if price comes back to test/hold that
support (accumulating buyers) and then breaks above the breakout high on strong
volume, Sentinel promotes it to a confirmed high-conviction entry.
"""

from __future__ import annotations

import logging
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

import yaml

from .strategies import Trigger, _sma

log = logging.getLogger(__name__)

WATCH_TTL_DAYS = 21  # expire watches after ~3 weeks if no retest breakout occurs
SUPPORT_TOUCH_TOLERANCE = 1.03  # intraday low within +3% of 1st support counts as a retest
SUPPORT_FAIL_TOLERANCE = 0.90  # close >10% below 1st support invalidates the watch


@dataclass
class WatchItem:
    symbol: str
    setup: str  # "fresh_ipo"
    watched_on: date
    support: float  # 1st support (original breakout ceiling)
    breakout_high: float  # high to clear on the 2nd breakout
    box_bottom: float
    expires_on: date
    touched_support: bool = False
    listed_on: date | None = None


def load_watches(state_dir: str) -> list[WatchItem]:
    path = Path(state_dir) / "watches.yaml"
    if not path.exists():
        return []
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except Exception as exc:  # noqa: BLE001
        log.error("bad watches state %s (%s) — treating as empty", path, exc)
        return []
    items: list[WatchItem] = []
    for raw in data.get("watches") or []:
        try:
            items.append(WatchItem(**raw))
        except Exception:
            log.exception("skipping malformed watch %r", raw)
    return items


def save_watches(state_dir: str, watches: list[WatchItem]) -> None:
    """Atomically write ``state/watches.yaml``."""
    path = Path(state_dir) / "watches.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"watches": [asdict(w) for w in watches]}
    content = yaml.safe_dump(payload, sort_keys=False, default_flow_style=False)
    fd, tmp_name = tempfile.mkstemp(prefix=".watches.", suffix=".tmp", dir=path.parent)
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


def register_watches(
    watch_triggers: list[Trigger],
    watches: list[WatchItem],
    open_keys: set[tuple[str, str]],
    today: date,
) -> list[Trigger]:
    """Add new low-volume breakout watches (deduped against existing watches & open positions).

    Returns the subset of ``watch_triggers`` newly added today so the caller only
    alerts once per watched breakout.
    """
    existing = {(w.symbol, w.setup) for w in watches}
    added: list[Trigger] = []
    for t in watch_triggers:
        key = (t.symbol, t.setup)
        if key in existing or key in open_keys:
            continue
        m = t.meta
        watches.append(
            WatchItem(
                symbol=t.symbol,
                setup=t.setup,
                watched_on=today,
                support=round(float(m.get("support", m.get("pivot", 0.0))), 2),
                breakout_high=round(float(m.get("high", m.get("close", 0.0))), 2),
                box_bottom=round(float(m.get("box_bottom", m.get("stop", 0.0))), 2),
                expires_on=today + timedelta(days=WATCH_TTL_DAYS),
                touched_support=False,
                listed_on=m.get("listed_on"),
            )
        )
        existing.add(key)
        added.append(t)
    return added


def check_watches(
    watches: list[WatchItem],
    candles: dict[str, list[dict]],
    today: date,
    volume_mult: float = 1.5,
) -> tuple[list[WatchItem], list[Trigger]]:
    """Evaluate active watches for support retests and 2nd-leg volume breakouts.

    Returns ``(remaining_watches, confirmed_retest_triggers)``.
    """
    remaining: list[WatchItem] = []
    confirmed: list[Trigger] = []

    for w in watches:
        if today > w.expires_on:
            continue
        bars = candles.get(w.symbol)
        if not bars:
            remaining.append(w)
            continue
        last = bars[-1]
        if last["date"] <= w.watched_on:
            remaining.append(w)
            continue

        # Support failed decisively -> drop watch.
        if last["close"] < w.support * SUPPORT_FAIL_TOLERANCE:
            continue

        # Price pulled back near 1st support and held -> mark retest observed.
        if last["low"] <= w.support * SUPPORT_TOUCH_TOLERANCE and last["close"] >= w.support * 0.95:
            w.touched_support = True

        # 2nd-leg breakout: close above the original breakout high with volume confirmation.
        prior_vols = [c["volume"] for c in bars[-11:-1]]
        avg_vol = _sma(prior_vols)
        vol_ratio = (last["volume"] / avg_vol) if avg_vol > 0 else 0.0
        if w.touched_support and last["close"] > w.breakout_high and vol_ratio >= volume_mult:
            confirmed.append(
                Trigger(
                    setup=w.setup,
                    symbol=w.symbol,
                    meta={
                        "pivot": w.breakout_high,
                        "support": w.support,
                        "box_bottom": w.box_bottom,
                        "close": last["close"],
                        "stop": min(last["low"], w.support),
                        "vol_ratio": vol_ratio,
                        "volume_mult": volume_mult,
                        "listed_on": w.listed_on,
                        "age_days": (today - w.listed_on).days if w.listed_on is not None else None,
                        "conviction": "high",
                        "retest": True,
                    },
                )
            )
            continue

        # Track higher intra-range highs so the 2nd breakout clears the full range.
        if last["high"] > w.breakout_high:
            w.breakout_high = round(float(last["high"]), 2)
        remaining.append(w)

    return remaining, confirmed
