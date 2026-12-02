"""Message-drafting tests: friendly, group-facing Telegram alerts."""

from __future__ import annotations

from datetime import date

from sentinel.alerts import digest, entry, position_action
from sentinel.positions import Position
from sentinel.strategies import Trigger


def test_ipo_entry_message():
    t = Trigger(
        setup="ipo_base",
        symbol="NSE:GYFTR",
        meta={
            "close": 512.0,
            "pivot": 508.0,
            "stop": 498.0,
            "vol_ratio": 2.3,
            "listed_on": date(2026, 8, 1),
            "age_days": 92,
        },
    )
    msg = entry(t)
    assert "🚀 GYFTR broke out" in msg
    assert "₹512" in msg and "₹498" in msg
    assert "New high since it listed" in msg
    assert "Tracking it now" in msg


def test_darvas_entry_message():
    t = Trigger(
        setup="darvas",
        symbol="NSE:INFY",
        meta={"box_top": 1840.0, "box_bottom": 1800.0, "close": 1850.0, "vol_ratio": 1.8, "buffer_pct": 0.5},
    )
    msg = entry(t)
    assert "📦 INFY broke out" in msg
    assert "₹1,840" in msg and "₹1,800" in msg
    assert "ceiling" in msg


def test_stop_raised_darvas():
    p = Position(
        symbol="NSE:INFY",
        setup="darvas",
        entered_on=date(2026, 12, 1),
        entry_price=1850.0,
        stop=1870.0,
        box_top=1870.0,
        box_bottom=1820.0,
    )
    msg = position_action({"kind": "stop_raised", "position": p})
    assert "safety line up to ₹1,870" in msg


def test_exit_inside_base():
    p = Position(
        symbol="NSE:GYFTR",
        setup="ipo_base",
        entered_on=date(2026, 12, 1),
        entry_price=512.0,
        stop=510.0,
        base_top=508.0,
        exit_reason="closed back inside base",
    )
    msg = position_action({"kind": "exit", "position": p})
    assert "exit" in msg and "₹508" in msg


def test_stopped_out_message():
    p = Position(
        symbol="NSE:X",
        setup="darvas",
        entered_on=date(2026, 12, 1),
        entry_price=110.0,
        stop=110.0,
        exit_reason="stopped out",
    )
    msg = position_action({"kind": "exit", "position": p})
    assert "stopped out at ₹110" in msg


def test_digest():
    msg = digest(date(2026, 12, 2), new=2, raised=1, exited=0, open_count=8)
    assert "📊" in msg
    assert "2 alerts" in msg
    assert "1 safety line up" in msg
    assert "8 stocks" in msg


def test_digest_singular_when_quiet():
    msg = digest(date(2026, 12, 2), new=0, raised=0, exited=0, open_count=1)
    assert "nothing new" in msg
    assert "1 stock" in msg
