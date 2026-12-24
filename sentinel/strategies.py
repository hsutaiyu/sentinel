"""EOD strategy detectors: IPO base breakouts and Darvas boxes on recent listings.

Each detector works on daily candles and returns a ``Trigger`` with structured
``meta`` (pivot/box levels, volume ratio, suggested stop). Human-readable alert
text lives in ``alerts.py``; detectors only compute facts.

Parameters default to the setup sheets' values — the conservative (low) end of
each sheet's range — and can be overridden per ``rules/*.yaml`` file.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")

# Maps the strategy key in YAML to the setup tag stored on positions/universe.
STRATEGY_SETUPS = {
    "fresh_ipo_box": "fresh_ipo",
    "ipo_base_breakout": "ipo_base",
    "darvas_box": "darvas",
}


class StrategyConfig(BaseModel):
    """A YAML-configured EOD strategy (``rules/*.yaml`` with a ``strategy:`` key)."""

    name: str
    strategy: str  # "fresh_ipo_box" | "ipo_base_breakout" | "darvas_box"
    enabled: bool = True
    params: dict[str, Any] = Field(default_factory=dict)
    cooldown_days: int = 5  # retained for compatibility; dedupe is handled by positions now


@dataclass
class Trigger:
    setup: str  # "fresh_ipo" | "ipo_base" | "darvas"
    symbol: str
    meta: dict[str, Any] = field(default_factory=dict)


# --- parameter defaults (from the setup sheets + fresh IPO mini-box rules) ---

FRESH_IPO_DEFAULTS: dict[str, Any] = {
    "min_listing_age_days": 2,  # 2-28 days old: catches brand-new IPOs right after listing
    "max_listing_age_days": 28,
    "min_sessions": 3,  # listing day + >=1 box session + breakout session
    "min_box_sessions": 1,
    "max_box_sessions": 15,
    "range_max_pct": 0.25,  # tight post-listing mini-box range ceiling
    "close_buffer_pct": 0.0,
    "volume_mult": 1.5,  # >= 1.5x box avg = high conviction; < 1.5x = watch for retest
    "trail_ema": 10,  # faster 10-day EMA trail for fresh IPOs
}

IPO_DEFAULTS: dict[str, Any] = {
    "min_listing_age_days": 2,  # up to ~4 months old (candle count gates the 20-session base)
    "max_listing_age_days": 120,
    "base_sessions": 20,  # sheet: tight 2-6 week base
    "dryup_sessions": 5,  # recent sessions whose avg volume must be below base avg
    "range_max_pct": 0.35,  # (max high / min low - 1) ceiling over the base window
    "close_buffer_pct": 0.0,  # extra clearance above the pivot, e.g. 0.5 = 0.5%
    "volume_mult": 2.0,  # sheet: 2x-3x base volume (we default to the low end)
    "trail_ema": 20,  # sheet: "trail along the 10/20 EMA" (used by the position tracker)
}

DARVAS_DEFAULTS: dict[str, Any] = {
    "min_listing_age_days": 2,  # up to ~4 months old (candle count gates 50 EMA history)
    "max_listing_age_days": 120,
    "near_52w_high_pct": 5.0,  # universe: last close within this % of the 52w high
    "ema_fast": 20,  # scaled down from 50/200: new listings have <100 sessions of history
    "ema_slow": 50,
    "hold_sessions": 3,  # sessions a boundary must hold unbroken
    "box_lookback": 60,  # how far back to look for the most recent box
    "buffer_pct": 0.5,  # sheet: 0.5%-1% (low end)
    "volume_mult": 1.5,  # sheet: 1.5x-2.5x 20d volume (low end)
    "vol_sma": 20,
}


def _ema(values: list[float], n: int) -> float | None:
    """Standard SMA-seeded exponential moving average (matches Kite/TradingView)."""
    if n <= 0 or len(values) < n:
        return None
    k = 2 / (n + 1)
    ema = sum(values[:n]) / n
    for v in values[n:]:
        ema = v * k + ema * (1 - k)
    return ema


def _sma(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _listing_age(listed_on: date | None, today: date, params: dict[str, Any]) -> int | None:
    """Listing age in days if it sits inside the new-listing window, else None."""
    if listed_on is None:
        return None
    age = (today - listed_on).days
    if not (params["min_listing_age_days"] <= age <= params["max_listing_age_days"]):
        return None
    return age


def detect_ipo_base(
    symbol: str,
    candles: list[dict],
    listed_on: date | None,
    today: date | None = None,
    *,
    bypass_age_gate: bool = False,
    **params: Any,
) -> Trigger | None:
    """IPO Base Breakout (recent 3-4 month listings).

    Trigger: the latest close breaks above the post-listing peak (ATH) with
    volume >= ``volume_mult`` x the base average, after a tight consolidation
    with drying-up volume. Universe gate: listing age within the configured
    window (bypassed for manually added symbols).
    """
    p = {**IPO_DEFAULTS, **params}
    today = today or datetime.now(IST).date()
    if bypass_age_gate:
        age = (today - listed_on).days if listed_on is not None else None
    else:
        age = _listing_age(listed_on, today, p)
        if age is None:
            return None
    if len(candles) < p["base_sessions"] + 2:
        return None

    last = candles[-1]
    prior = candles[:-1]
    pivot = max(c["high"] for c in prior)  # post-listing peak / ATH

    base = prior[-p["base_sessions"]:]
    base_avg_vol = _sma([c["volume"] for c in base])
    if base_avg_vol <= 0:
        return None

    # Tight consolidation: bounded range over the base window.
    base_range = max(c["high"] for c in base) / min(c["low"] for c in base) - 1
    if base_range > p["range_max_pct"]:
        return None

    # Volume dry-up: recent sessions quieter than the base average.
    dryup_avg = _sma([c["volume"] for c in base[-p["dryup_sessions"]:]])
    if dryup_avg >= base_avg_vol:
        return None

    # Trigger: close above the pivot with a volume spike.
    if last["close"] <= pivot * (1 + p["close_buffer_pct"] / 100):
        return None
    vol_ratio = last["volume"] / base_avg_vol
    if vol_ratio < p["volume_mult"]:
        return None

    stop = last["low"]
    return Trigger(
        setup="ipo_base",
        symbol=symbol,
        meta={
            "pivot": pivot,
            "close": last["close"],
            "vol_ratio": vol_ratio,
            "stop": stop,
            "listed_on": listed_on,
            "age_days": age,
            "volume_mult": p["volume_mult"],
        },
    )


def _find_box(candles: list[dict], hold: int, lookback: int) -> tuple[float, float] | None:
    """Most recent Darvas box: a top that held ``hold`` sessions, then a bottom
    that held ``hold`` sessions, with closes staying inside. Returns (top, bottom)."""
    n = len(candles)
    start = max(0, n - 1 - lookback)  # box must form before the latest candle

    top_idx = None
    for i in range(n - 1 - hold, start - 1, -1):  # newest first
        h = candles[i]["high"]
        if all(candles[j]["high"] < h for j in range(i + 1, i + 1 + hold)):
            top_idx = i
            break
    if top_idx is None:
        return None
    top = candles[top_idx]["high"]

    bottom_idx = None
    for i in range(n - 1 - hold, top_idx, -1):
        l = candles[i]["low"]
        if all(candles[j]["low"] > l for j in range(i + 1, i + 1 + hold)):
            bottom_idx = i
            break
    if bottom_idx is None:
        return None
    bottom = min(c["low"] for c in candles[top_idx + 1 : bottom_idx + 1])

    # Consolidation: closes since the bottom formed stay inside the box
    # (the latest candle may be the breakout, so exclude it).
    for c in candles[bottom_idx + 1 : -1]:
        if c["close"] > top or c["close"] < bottom:
            return None
    return (top, bottom)


def detect_darvas(
    symbol: str,
    candles: list[dict],
    listed_on: date | None,
    today: date | None = None,
    *,
    bypass_age_gate: bool = False,
    **params: Any,
) -> Trigger | None:
    """Classic Darvas box breakout with volume confirmation, on recent listings.

    Universe gate: listing age within the configured window (bypassed for
    manually added symbols), near the post-listing (52-week) high and above the
    fast/slow EMAs. Trigger: close above the established box top by
    ``buffer_pct``% with volume >= ``volume_mult`` x the 20-day volume SMA.
    """
    p = {**DARVAS_DEFAULTS, **params}
    today = today or datetime.now(IST).date()
    if not bypass_age_gate and _listing_age(listed_on, today, p) is None:
        return None
    if len(candles) < p["ema_slow"] + 10:
        return None

    last = candles[-1]
    closes = [c["close"] for c in candles]
    high_52w = max(c["high"] for c in candles[-252:])

    # Universe filter.
    if last["close"] < (1 - p["near_52w_high_pct"] / 100) * high_52w:
        return None
    ema_fast = _ema(closes, p["ema_fast"])
    ema_slow = _ema(closes, p["ema_slow"])
    if ema_fast is None or ema_slow is None:
        return None
    if last["close"] < ema_fast or last["close"] < ema_slow:
        return None

    box = _find_box(candles, p["hold_sessions"], p["box_lookback"])
    if box is None:
        return None
    top, bottom = box

    if last["close"] <= top * (1 + p["buffer_pct"] / 100):
        return None
    vol_sma = _sma([c["volume"] for c in candles[-p["vol_sma"] - 1 : -1]])
    if vol_sma <= 0:
        return None
    vol_ratio = last["volume"] / vol_sma
    if vol_ratio < p["volume_mult"]:
        return None

    return Trigger(
        setup="darvas",
        symbol=symbol,
        meta={
            "box_top": top,
            "box_bottom": bottom,
            "close": last["close"],
            "vol_ratio": vol_ratio,
            "buffer_pct": p["buffer_pct"],
            "volume_mult": p["volume_mult"],
        },
    )


def detect_fresh_ipo_box(
    symbol: str,
    candles: list[dict],
    listed_on: date | None,
    today: date | None = None,
    *,
    bypass_age_gate: bool = False,
    **params: Any,
) -> Trigger | None:
    """Fresh IPO Mini-Box Breakout (brand-new 4-45 day listings).

    Catches early post-listing breakouts (like a 5-day or 11-day IPO consolidating
    inside a tight range after listing day and breaking to a new post-listing high).

    Graded into two conviction tiers based on breakout volume vs. consolidation avg:
    - ``conviction == "high"``: volume >= ``volume_mult`` x box avg -> opens a trade.
    - ``conviction == "watch"``: clean price breakout on lighter volume -> watches
      the old breakout ceiling (1st support) for a pullback and 2nd-leg breakout.
    """
    p = {**FRESH_IPO_DEFAULTS, **params}
    today = today or datetime.now(IST).date()
    if bypass_age_gate:
        age = (today - listed_on).days if listed_on is not None else None
    else:
        age = _listing_age(listed_on, today, p)
        if age is None:
            return None
    if len(candles) < int(p["min_sessions"]):
        return None

    last = candles[-1]
    prior = candles[:-1]
    # Post-listing consolidation bars (exclude listing-day spike bar at index 0).
    post_listing = prior[1:]
    if len(post_listing) < int(p["min_box_sessions"]):
        return None
    box_bars = post_listing[-int(p["max_box_sessions"]) :]

    box_low = min(c["low"] for c in box_bars)
    if box_low <= 0:
        return None
    box_top = max(c["high"] for c in box_bars)
    box_range = box_top / box_low - 1
    if box_range > float(p["range_max_pct"]):
        return None

    pivot = max(c["high"] for c in prior)  # post-listing peak (including Day 1)
    if last["close"] <= pivot * (1 + float(p["close_buffer_pct"]) / 100):
        return None

    box_avg_vol = _sma([c["volume"] for c in box_bars])
    if box_avg_vol <= 0:
        return None
    vol_ratio = last["volume"] / box_avg_vol
    conviction = "high" if vol_ratio >= float(p["volume_mult"]) else "watch"

    return Trigger(
        setup="fresh_ipo",
        symbol=symbol,
        meta={
            "pivot": pivot,
            "box_top": box_top,
            "box_bottom": box_low,
            "close": last["close"],
            "high": last["high"],
            "stop": last["low"],
            "vol_ratio": vol_ratio,
            "volume_mult": p["volume_mult"],
            "box_sessions": len(box_bars),
            "listed_on": listed_on,
            "age_days": age,
            "conviction": conviction,
            "support": pivot,
        },
    )


_DETECTORS = {
    "fresh_ipo_box": detect_fresh_ipo_box,
    "ipo_base_breakout": detect_ipo_base,
    "darvas_box": detect_darvas,
}


def load_strategy_configs(rules_dir: str | Path) -> list[StrategyConfig]:
    """Parse strategy-config files (those with a ``strategy:`` key)."""
    directory = Path(rules_dir)
    configs: list[StrategyConfig] = []
    seen: set[str] = set()
    if not directory.exists():
        log.warning("rules dir %s does not exist; no strategies loaded", directory)
        return configs
    for path in sorted([*directory.glob("*.yaml"), *directory.glob("*.yml")]):
        try:
            data = yaml.safe_load(path.read_text()) or {}
        except Exception as exc:  # noqa: BLE001 - surface & skip bad files
            log.error("skipping unreadable strategy file %s: %s", path.name, exc)
            continue
        if "strategy" not in data:
            continue
        try:
            cfg = StrategyConfig.model_validate(data)
        except Exception as exc:  # noqa: BLE001
            log.error("skipping invalid strategy config %s: %s", path.name, exc)
            continue
        if cfg.name in seen:
            log.error("skipping duplicate strategy name %r in %s", cfg.name, path.name)
            continue
        seen.add(cfg.name)
        configs.append(cfg)

    log.info("loaded %d strategy config(s) from %s", len(configs), rules_dir)
    return configs


def run_strategy_scan(
    configs: list[StrategyConfig],
    symbols_by_setup: dict[str, list[str]],
    candles: dict[str, list[dict]],
    listed_on_by_symbol: dict[str, date] | None = None,
    today: date | None = None,
    manual_symbols_by_setup: dict[str, set[str]] | None = None,
) -> list[Trigger]:
    """Run every enabled strategy over its scan list using freshly downloaded candles."""
    listed_on_by_symbol = listed_on_by_symbol or {}
    manual_symbols_by_setup = manual_symbols_by_setup or {}
    triggers: list[Trigger] = []
    for cfg in configs:
        if not cfg.enabled:
            continue
        detector = _DETECTORS.get(cfg.strategy)
        setup = STRATEGY_SETUPS.get(cfg.strategy)
        if detector is None or setup is None:
            log.error("unknown strategy %r in config %s", cfg.strategy, cfg.name)
            continue
        manual_for_setup = manual_symbols_by_setup.get(setup, set())
        for symbol in symbols_by_setup.get(setup, []):
            bars = candles.get(symbol)
            if not bars:
                continue
            try:
                t = detector(
                    symbol,
                    bars,
                    listed_on_by_symbol.get(symbol),
                    today,
                    bypass_age_gate=symbol in manual_for_setup,
                    **cfg.params,
                )
            except Exception:
                log.exception("detector %s failed on %s", cfg.name, symbol)
                continue
            if t:
                triggers.append(t)
    log.info("strategy scan: %d trigger(s)", len(triggers))
    return triggers
