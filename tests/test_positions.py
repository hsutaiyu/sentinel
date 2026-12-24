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


def test_ipo_does_not_stop_out_using_same_day_raised_ema():
    """Today's intraday low must be tested against yesterday's stop, not today's new EMA."""
    pos = Position(
        symbol="NSE:X",
        setup="ipo_base",
        entered_on=date(2025, 1, 1),
        entry_price=100.0,
        stop=105.0,
        base_top=95.0,
        listed_on=date(2025, 1, 1),
        trail_ema=20,
    )
    candles = _rising_series(n=60, start_close=100.0, step=0.4)
    # Last close is 123.6, EMA(20) is ~119.8. Intraday low dipped to 112 (above old stop 105,
    # below today's closing EMA 119.8): should stay OPEN and raise stop for tomorrow.
    candles[-1]["low"] = 112.0
    actions = check_positions([pos], {"NSE:X": candles}, today=date(2025, 10, 30))
    assert pos.status == "open"
    assert pos.stop > 115.0
    assert [a["kind"] for a in actions] == ["stop_raised"]


def test_darvas_does_not_raise_stop_and_exit_on_same_bar():
    """If today's bar breaches the existing stop, exit immediately without raising stop."""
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
    # Low dips to 111.0 (above old stop 110.0, below new box floor 112.0):
    # must stay open and raise stop to 112.0 for tomorrow, NOT stop out today.
    candles[-1]["low"] = 111.0
    actions = check_positions([pos], {"NSE:X": candles}, today=date(2025, 10, 30))
    assert pos.status == "open"
    assert pos.stop == 112.0
    assert [a["kind"] for a in actions] == ["stop_raised"]


def test_save_positions_rounds_prices_and_writes_atomically(tmp_path):
    from sentinel.positions import load_positions, save_positions

    t = Trigger(
        setup="darvas",
        symbol="NSE:ROUND",
        meta={"box_top": 44.900001525878906, "box_bottom": 39.0099983215332, "close": 49.470001220703125},
    )
    positions: list[Position] = []
    open_positions_from_entries([t], positions, {}, today=date(2026, 8, 17))
    save_positions(str(tmp_path), positions)

    loaded = load_positions(str(tmp_path))
    assert len(loaded) == 1
    assert loaded[0].entry_price == 49.47
    assert loaded[0].stop == 44.9
    assert loaded[0].box_bottom == 39.01
    assert loaded[0].qty == 202  # 10,000 // 49.47
    # No stray temp files left behind.
    assert [p.name for p in tmp_path.iterdir()] == ["positions.yaml"]


def test_gap_down_stop_fills_at_open_not_optimistic_stop():
    pos = Position(
        symbol="NSE:GAP",
        setup="darvas",
        entered_on=date(2025, 1, 1),
        entry_price=111.0,
        stop=110.0,
        qty=90,
        box_top=110.0,
        box_bottom=105.0,
    )
    candles = _rising_series(start_close=115.0, step=0.1)
    # Gapped down below the 110 stop: opened at 104, low 102, close 105.
    candles[-1].update({"open": 104.0, "high": 106.0, "low": 102.0, "close": 105.0})
    actions = check_positions([pos], {"NSE:GAP": candles}, today=date(2025, 10, 30))
    assert pos.status == "exited"
    assert pos.exit_price == 104.0
    assert [a["kind"] for a in actions] == ["exit"]
