"""Position-tracking tests: auto-open, trailing stops, and exits."""

from __future__ import annotations

from datetime import date, timedelta

from sentinel.positions import Position, check_positions, open_positions_from_entries
from sentinel.strategies import Trigger


def _c(day: date, o: float, h: float, l: float, c: float, v: float = 1000.0) -> dict:
    return {"date": day, "open": o, "high": h, "low": l, "close": c, "volume": v}


def _rising_series(n: int = 60, start_close: float = 100.0, step: float = 0.4) -> list[dict]:
    """Strictly rising closes (and highs), so no Darvas box forms."""
    start = date(2025, 9, 1)
    out = []
    for i in range(n):
        c = start_close + i * step
        out.append(_c(start + timedelta(days=i), c - 0.5, c + 1, c - 1, c))
    return out


def _higher_box_series() -> list[dict]:
    """A new 112-120 box (top 120 holds 3, bottom 112 holds 3) + one inside candle."""
    start = date(2025, 9, 1)
    candles = [_c(start, 115, 120, 114, 116)]
    day = start
    for h in [119, 118.5, 119]:
        day = day + timedelta(days=1)
        candles.append(_c(day, 116, h, 115, 116.5))
    day = day + timedelta(days=1)
    candles.append(_c(day, 116, 118, 112, 117))
    for l in [113, 112.5, 113.2]:
        day = day + timedelta(days=1)
        candles.append(_c(day, 116, 119, l, 117))
    day = day + timedelta(days=1)
    candles.append(_c(day, 117, 119.5, 116, 118))
    return candles


# --- opening positions from entry triggers ---


def test_open_ipo_position_uses_breakout_low_stop():
    t = Trigger(
        setup="ipo_base",
        symbol="NSE:NEWIPO",
        meta={
            "close": 131.0,
            "pivot": 130.0,
            "stop": 124.0,
            "vol_ratio": 2.5,
            "listed_on": date(2026, 6, 1),
            "age_days": 77,
        },
    )
    positions: list[Position] = []
    opened = open_positions_from_entries(
        [t], positions, {"NSE:NEWIPO": date(2026, 6, 1)}, today=date(2026, 8, 17), trail_ema=20
    )
    assert len(opened) == 1
    p = positions[0]
    assert p.symbol == "NSE:NEWIPO"
    assert p.setup == "ipo_base"
    assert p.stop == 124.0
    assert p.base_top == 130.0


def test_duplicate_entry_is_not_reopened():
    t = Trigger(
        setup="darvas",
        symbol="NSE:MOMO",
        meta={"box_top": 110.0, "box_bottom": 105.0, "close": 111.0, "vol_ratio": 2.5},
    )
    positions = [
        Position(
            symbol="NSE:MOMO",
            setup="darvas",
            entered_on=date(2026, 8, 1),
            entry_price=111.0,
            stop=110.0,
            box_top=110.0,
            box_bottom=105.0,
        )
    ]
    opened = open_positions_from_entries([t], positions, {}, today=date(2026, 8, 17))
    assert opened == []
    assert len(positions) == 1  # no duplicate added


# --- checking positions: IPO trail + exits ---


def test_ipo_trail_raises_stop_along_ema():
    pos = Position(
        symbol="NSE:X",
        setup="ipo_base",
        entered_on=date(2025, 1, 1),
        entry_price=100.0,
        stop=100.0,
        base_top=95.0,
        listed_on=date(2025, 1, 1),
        trail_ema=20,
    )
    candles = _rising_series()
    actions = check_positions([pos], {"NSE:X": candles}, today=date(2025, 10, 30))
    assert pos.stop > 100.0  # ratcheted up toward the EMA
    assert any(a["kind"] == "stop_raised" for a in actions)
    assert pos.status == "open"


def test_ipo_exit_when_close_back_inside_base():
    pos = Position(
        symbol="NSE:X",
        setup="ipo_base",
        entered_on=date(2025, 1, 1),
        entry_price=120.0,
        stop=110.0,
        base_top=118.0,
        listed_on=date(2025, 1, 1),
        trail_ema=20,
    )
    candles = _rising_series()
    candles[-1]["close"] = 116.0
    candles[-1]["low"] = 115.0
    actions = check_positions([pos], {"NSE:X": candles}, today=date(2025, 10, 30))
    assert pos.status == "exited"
    assert pos.exit_reason == "closed back inside base"
    assert any(a["kind"] == "exit" for a in actions)


# --- checking positions: Darvas trail + exit ---


def test_darvas_new_higher_box_raises_stop():
    pos = Position(
        symbol="NSE:X",
        setup="darvas",
        entered_on=date(2025, 1, 1),
        entry_price=111.0,
        stop=110.0,
        box_top=110.0,
        box_bottom=105.0,
    )
    candles = _higher_box_series()
    actions = check_positions([pos], {"NSE:X": candles}, today=date(2025, 10, 30))
    assert pos.stop == 112.0  # moved to the new box floor
    assert pos.box_top == 120.0
    assert any(a["kind"] == "stop_raised" for a in actions)
    assert pos.status == "open"


def test_darvas_stopped_out():
    pos = Position(
        symbol="NSE:X",
        setup="darvas",
        entered_on=date(2025, 1, 1),
        entry_price=111.0,
        stop=110.0,
        box_top=110.0,
        box_bottom=105.0,
    )
    candles = _rising_series(start_close=108.0, step=0.1)
    candles[-1]["low"] = 109.0  # trades through the stop
    candles[-1]["close"] = 109.5
    actions = check_positions([pos], {"NSE:X": candles}, today=date(2025, 10, 30))
    assert pos.status == "exited"
    assert pos.exit_reason == "stopped out"
    assert any(a["kind"] == "exit" for a in actions)
