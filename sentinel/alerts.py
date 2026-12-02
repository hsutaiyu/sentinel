"""Friendly, group-facing Telegram message drafting.

Sentinel alerts go to a shared group, so the voice is warm and collective ("we")
and the language is plain — no trader jargon. Each alert is short: what happened,
the key number, and what to do.
"""

from __future__ import annotations

from .positions import Position
from .strategies import Trigger


def _sym(symbol: str) -> str:
    """Strip the 'EXCHANGE:' prefix so friends just see the ticker (e.g. GYFTR)."""
    return symbol.split(":", 1)[-1]


def _inr(x: float) -> str:
    """Format a price in rupees, dropping a redundant '.00' (₹1,850 not ₹1,850.00)."""
    return f"₹{x:,.2f}".removesuffix(".00")


def entry(t: Trigger) -> str:
    m = t.meta
    if t.setup == "ipo_base":
        return (
            f"🚀 {_sym(t.symbol)} broke out · {_inr(m['close'])}\n"
            f"New high since it listed, on {m['vol_ratio']:.1f}× usual volume.\n"
            f"Safety line: {_inr(m['stop'])}.\n"
            "→ Tracking it now."
        )
    # darvas
    return (
        f"📦 {_sym(t.symbol)} broke out · {_inr(m['close'])}\n"
        f"Above its ceiling ({_inr(m['box_top'])}), on {m['vol_ratio']:.1f}× usual volume.\n"
        f"Safety line: {_inr(m['box_top'])} (or {_inr(m['box_bottom'])} for more room).\n"
        "→ Tracking it now."
    )


def position_action(action: dict) -> str:
    kind = action["kind"]
    p: Position = action["position"]
    if kind == "stop_raised":
        if p.setup == "darvas":
            return f"📈 {_sym(p.symbol)} — safety line up to {_inr(p.stop)}"
        return f"📈 {_sym(p.symbol)} — safety line up to {_inr(p.stop)} ({p.trail_ema}-day trend)"
    # exit
    if p.setup == "ipo_base" and p.exit_reason == "closed back inside base":
        return f"📉 {_sym(p.symbol)} — exit. Closed back below {_inr(p.base_top)}."
    return f"🛑 {_sym(p.symbol)} — stopped out at {_inr(p.stop)}"


def digest(day, new: int, raised: int, exited: int, open_count: int) -> str:
    parts: list[str] = []
    if new:
        parts.append(f"{new} alert{'s' if new != 1 else ''}")
    if raised:
        parts.append(f"{raised} safety line{'s' if raised != 1 else ''} up")
    if exited:
        parts.append(f"{exited} exit{'s' if exited != 1 else ''}")
    summary = " · ".join(parts) if parts else "nothing new"
    return (
        f"📊 {day:%a %d %b}\n"
        f"{summary}\n"
        f"Watching {open_count} stock{'s' if open_count != 1 else ''}"
    )
