"""Message-drafting tests: friendly, plain-English Telegram alerts & scorecard."""

from __future__ import annotations

from datetime import date

from sentinel.alerts import digest, entry, position_action, weekly_scorecard
from sentinel.paper import summarize_portfolio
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
    assert "🚀 <b>GYFTR broke out</b>" in msg
    assert "₹512" in msg and "₹498" in msg
    assert "New high since it listed" in msg
    assert "Buy 19 shares" in msg
    assert "tradingview.com/chart/?symbol=NSE%3AGYFTR" in msg
    assert "Tracking it now" in msg


def test_darvas_entry_message():
    t = Trigger(
        setup="darvas",
        symbol="NSE:INFY",
        meta={"box_top": 1840.0, "box_bottom": 1800.0, "close": 1850.0, "vol_ratio": 1.8, "buffer_pct": 0.5},
    )
    msg = entry(t)
    assert "📦 <b>INFY broke out</b>" in msg
    assert "₹1,840" in msg and "₹1,800" in msg
    assert "Buy 5 shares" in msg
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
    assert "+1.1% locked in" in msg


def test_exit_inside_base():
    p = Position(
        symbol="NSE:GYFTR",
        setup="ipo_base",
        entered_on=date(2026, 12, 1),
        exited_on=date(2026, 12, 6),
        entry_price=512.0,
        stop=510.0,
        qty=19,
        exit_price=505.0,
        base_top=508.0,
        status="exited",
        exit_reason="closed back inside base",
    )
    msg = position_action({"kind": "exit", "position": p})
    assert "exit @ ₹505" in msg and "₹508" in msg
    assert "-₹133" in msg and "in 5d" in msg


def test_stopped_out_message():
    p = Position(
        symbol="NSE:X",
        setup="darvas",
        entered_on=date(2026, 12, 1),
        exited_on=date(2026, 12, 3),
        entry_price=120.0,
        stop=110.0,
        qty=83,
        exit_price=110.0,
        status="exited",
        exit_reason="stopped out",
    )
    msg = position_action({"kind": "exit", "position": p})
    assert "🛑 <b>X</b> — stopped out @ ₹110" in msg
    assert "-₹830" in msg


def test_winning_stop_out_uses_green_check():
    p = Position(
        symbol="NSE:WIN",
        setup="ipo_base",
        entered_on=date(2026, 12, 1),
        exited_on=date(2026, 12, 15),
        entry_price=100.0,
        stop=115.0,
        qty=100,
        exit_price=115.0,
        status="exited",
        exit_reason="stopped out",
    )
    msg = position_action({"kind": "exit", "position": p})
    assert "✅ <b>WIN</b>" in msg
    assert "+₹1,500 (+15.0%)" in msg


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


def test_html_escapes_ampersand_tickers():
    t = Trigger(
        setup="darvas",
        symbol="NSE:M&M",
        meta={"box_top": 3000.0, "box_bottom": 2900.0, "close": 3025.0, "vol_ratio": 2.0, "buffer_pct": 0.5},
    )
    msg = entry(t)
    assert "M&amp;M broke out" in msg
    assert "M&M " not in msg


def test_digest_includes_warning_when_degraded():
    msg = digest(date(2026, 12, 2), new=0, raised=0, exited=0, open_count=3, warning="NSE fetch failed")
    assert "⚠️ NSE fetch failed" in msg


def test_weekly_scorecard_renders_portfolio_and_setups():
    positions = [
        Position(
            symbol="NSE:SONA",
            setup="ipo_base",
            entered_on=date(2026, 12, 2),
            exited_on=date(2026, 12, 17),
            entry_price=100.0,
            stop=112.0,
            status="exited",
            exit_reason="stopped out",
            qty=100,
            exit_price=112.0,
        ),
        Position(
            symbol="NSE:INFY",
            setup="darvas",
            entered_on=date(2026, 12, 10),
            entry_price=1000.0,
            stop=980.0,
            status="open",
            qty=10,
            last_price=1050.0,
        ),
    ]
    summary = summarize_portfolio(positions, as_of=date(2026, 12, 25))
    msg = weekly_scorecard(date(2026, 12, 25), summary)
    assert "🏆 <b>Weekly Paper Scorecard</b>" in msg
    assert "₹101,700" in msg
    assert "IPO Base" in msg and "Darvas Box" in msg
    assert "INFY (Darvas Box)" in msg


def test_fresh_ipo_high_conviction_retest_and_watch_alerts():
    from sentinel.alerts import watch

    high = Trigger(
        setup="fresh_ipo",
        symbol="NSE:PRISMOYO",
        meta={
            "close": 17.23,
            "pivot": 16.20,
            "stop": 14.93,
            "box_bottom": 14.51,
            "vol_ratio": 2.54,
            "box_sessions": 3,
            "age_days": 6,
            "conviction": "high",
        },
    )
    msg_high = entry(high)
    assert "⚡ <b>Fresh IPO (6d) · PRISMOYO broke out</b>" in msg_high
    assert "3-day tight box" in msg_high
    assert "high conviction" in msg_high

    low = Trigger(
        setup="fresh_ipo",
        symbol="NSE:ENCUBE",
        meta={"close": 1103.35, "support": 1079.0, "vol_ratio": 0.74, "age_days": 14, "conviction": "watch"},
    )
    msg_watch = watch(low)
    assert "👀 <b>Fresh IPO (14d) · ENCUBE on watch</b>" in msg_watch
    assert "1st support near ₹1,079" in msg_watch

    retest = Trigger(
        setup="fresh_ipo",
        symbol="NSE:ENCUBE",
        meta={
            "close": 1132.0,
            "support": 1079.0,
            "stop": 1079.0,
            "vol_ratio": 2.4,
            "age_days": 19,
            "conviction": "high",
            "retest": True,
        },
    )
    msg_retest = entry(retest)
    assert "🔁 <b>Fresh IPO (19d) · ENCUBE 2nd breakout confirmed</b>" in msg_retest
    assert "Held 1st support near ₹1,079" in msg_retest
