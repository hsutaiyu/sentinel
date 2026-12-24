"""Paper trading lab tests: sizing, legacy fallback, gap-down fills, and portfolio summaries."""

from __future__ import annotations

from datetime import date

from sentinel.paper import evaluate_trade, size_position, summarize_portfolio
from sentinel.positions import Position


def test_size_position_handles_normal_expensive_and_zero_prices():
    assert size_position(134.65, 10_000.0) == 74
    assert size_position(25_000.0, 10_000.0) == 1  # expensive stock still gets 1 share
    assert size_position(0.0, 10_000.0) == 0


def test_evaluate_trade_derives_qty_and_exit_for_legacy_positions():
    # Legacy row from pre-paper-lab state/positions.yaml (qty=0, exit_price=None)
    p = Position(
        symbol="NSE:SONA",
        setup="ipo_base",
        entered_on=date(2026, 12, 2),
        entry_price=134.64,
        stop=148.10,
        status="exited",
        exited_on=date(2026, 12, 17),
        exit_reason="stopped out",
    )
    tr = evaluate_trade(p, allocation=10_000.0)
    assert tr is not None
    assert tr.qty == 74
    assert tr.current_price == 148.1
    assert tr.pnl_inr == round((148.1 - 134.64) * 74, 2)
    assert tr.days_held == 15


def test_summarize_portfolio_tracks_realized_unrealized_and_setups():
    positions = [
        Position(
            symbol="NSE:WIN",
            setup="ipo_base",
            entered_on=date(2026, 12, 1),
            entry_price=100.0,
            stop=110.0,
            status="exited",
            exited_on=date(2026, 12, 10),
            exit_reason="stopped out",
            qty=100,
            exit_price=120.0,
        ),
        Position(
            symbol="NSE:LOSS",
            setup="darvas",
            entered_on=date(2026, 12, 2),
            entry_price=200.0,
            stop=190.0,
            status="exited",
            exited_on=date(2026, 12, 5),
            exit_reason="stopped out",
            qty=50,
            exit_price=190.0,
        ),
        Position(
            symbol="NSE:LIVE",
            setup="darvas",
            entered_on=date(2026, 12, 8),
            entry_price=500.0,
            stop=490.0,
            status="open",
            qty=20,
            last_price=550.0,
        ),
    ]
    summary = summarize_portfolio(positions, as_of=date(2026, 12, 24), starting_capital=100_000.0)
    assert summary.closed_count == 2
    assert summary.open_count == 1
    assert summary.wins == 1
    assert summary.losses == 1
    assert summary.win_rate_pct == 50.0
    assert summary.realized_pnl == 1500.0  # +2000 - 500
    assert summary.unrealized_pnl == 1000.0  # (550 - 500) * 20
    assert summary.total_pnl == 2500.0
    assert summary.equity == 102_500.0
    assert summary.best_closed is not None and summary.best_closed.symbol == "NSE:WIN"
    assert summary.worst_closed is not None and summary.worst_closed.symbol == "NSE:LOSS"
    assert summary.by_setup["ipo_base"].wins == 1
    assert summary.by_setup["darvas"].open_count == 1
