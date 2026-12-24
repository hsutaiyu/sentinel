"""Detector tests: synthetic candle series through the IPO-base and Darvas logic."""

from __future__ import annotations

from datetime import date, timedelta

from sentinel.strategies import detect_darvas, detect_ipo_base

TODAY = date(2026, 8, 17)
LISTED = TODAY - timedelta(days=100)  # inside the 90-120d new-listing window


def _candle(day: date, o: float, h: float, l: float, c: float, v: float) -> dict:
    return {"date": day, "open": o, "high": h, "low": l, "close": c, "volume": v}


def _ipo_series(breakout_volume: float) -> list[dict]:
    """45 days: listing-day spike to 130, then a tight 110-125 base with
    declining volume; final candle closes at 131 (above the 130 pivot)."""
    candles = []
    start = TODAY - timedelta(days=59)
    candles.append(_candle(start, 100, 130, 95, 120, 5000))
    for i in range(1, 45):
        day = start + timedelta(days=i)
        mid = 117 + (i % 5)
        vol = 2000 - i * 30
        candles.append(_candle(day, mid - 2, mid + 3, mid - 7, mid, vol))
    last_vol = breakout_volume if breakout_volume else candles[-1]["volume"]
    candles.append(_candle(TODAY, 126, 132, 124, 131, last_vol))
    return candles


class TestIpoBase:
    def test_breakout_with_volume_triggers(self):
        candles = _ipo_series(breakout_volume=3000)
        t = detect_ipo_base("NSE:NEWIPO", candles, listed_on=LISTED, today=TODAY)
        assert t is not None
        assert t.setup == "ipo_base"
        assert t.meta["close"] == 131.0
        assert t.meta["pivot"] == 130.0
        assert t.meta["stop"] == 124.0  # breakout-day low

    def test_breakout_without_volume_does_not_trigger(self):
        candles = _ipo_series(breakout_volume=500)
        assert detect_ipo_base("NSE:NEWIPO", candles, listed_on=LISTED, today=TODAY) is None

    def test_listing_too_old_is_filtered(self):
        candles = _ipo_series(breakout_volume=3000)
        assert detect_ipo_base("NSE:OLD", candles, listed_on=TODAY - timedelta(days=130), today=TODAY) is None

    def test_listing_too_new_is_filtered(self):
        candles = _ipo_series(breakout_volume=3000)
        assert detect_ipo_base("NSE:FRESH", candles, listed_on=TODAY - timedelta(days=10), today=TODAY) is None

    def test_no_breakout_close_does_not_trigger(self):
        candles = _ipo_series(breakout_volume=3000)
        candles[-1]["close"] = 128
        assert detect_ipo_base("NSE:NEWIPO", candles, listed_on=LISTED, today=TODAY) is None


def _darvas_series(breakout_volume: float) -> list[dict]:
    """~64 sessions (a ~3-month-old listing's whole history): steady uptrend, a
    105-110 box that holds 3+ sessions both ways, then a close at 111 (above
    110 * 1.005 buffer)."""
    candles = []
    start = TODAY - timedelta(days=99)
    for i in range(55):
        day = start + timedelta(days=i)
        c = 80 + i * 0.2
        candles.append(_candle(day, c - 0.3, c + 0.5, c - 0.6, c, 1000))
    day = start + timedelta(days=55)
    candles.append(_candle(day, 105, 110, 104.5, 106, 1000))
    for i, h in enumerate([109, 108.5, 109]):
        candles.append(_candle(day + timedelta(days=i + 1), 106, h, 105.5, 106.5, 1000))
    d2 = day + timedelta(days=4)
    candles.append(_candle(d2, 106, 108, 105, 107, 1000))
    for i, l in enumerate([106, 105.5, 106.2]):
        candles.append(_candle(d2 + timedelta(days=i + 1), 107, 109, l, 107.5, 1000))
    candles.append(_candle(TODAY, 108, 111.5, 107.8, 111, breakout_volume))
    return candles


class TestDarvas:
    def test_breakout_with_volume_triggers(self):
        candles = _darvas_series(breakout_volume=2500)
        t = detect_darvas("NSE:NEWIPO", candles, listed_on=LISTED, today=TODAY)
        assert t is not None
        assert t.setup == "darvas"
        assert t.meta["box_top"] == 110.0
        assert t.meta["box_bottom"] == 105.0
        assert t.meta["close"] == 111.0

    def test_breakout_without_volume_does_not_trigger(self):
        candles = _darvas_series(breakout_volume=1200)
        assert detect_darvas("NSE:NEWIPO", candles, listed_on=LISTED, today=TODAY) is None

    def test_close_under_buffer_does_not_trigger(self):
        candles = _darvas_series(breakout_volume=2500)
        candles[-1]["close"] = 110.4
        assert detect_darvas("NSE:NEWIPO", candles, listed_on=LISTED, today=TODAY) is None

    def test_listing_outside_age_window_is_filtered(self):
        candles = _darvas_series(breakout_volume=2500)
        assert detect_darvas("NSE:OLD", candles, listed_on=TODAY - timedelta(days=400), today=TODAY) is None
        assert detect_darvas("NSE:FRESH", candles, listed_on=TODAY - timedelta(days=45), today=TODAY) is None

    def test_too_little_history_is_skipped(self):
        candles = _darvas_series(breakout_volume=2500)[:40]
        assert detect_darvas("NSE:NEWIPO", candles, listed_on=LISTED, today=TODAY) is None

    def test_manual_override_bypasses_age_gate(self):
        candles = _darvas_series(breakout_volume=2500)
        t = detect_darvas("NSE:MANUAL", candles, listed_on=None, today=TODAY, bypass_age_gate=True)
        assert t is not None
        assert t.setup == "darvas"


def test_ema_uses_sma_seed_and_guards_short_series():
    from sentinel.strategies import _ema

    assert _ema([10.0, 20.0], 5) is None
    assert _ema([10.0, 20.0, 30.0], 0) is None
    # First N closes seed with their simple mean; subsequent values apply k = 2/(n+1).
    # For n=3: seed = (10+20+30)/3 = 20.0; next value 40 -> 40*0.5 + 20*0.5 = 30.0
    assert _ema([10.0, 20.0, 30.0], 3) == 20.0
    assert _ema([10.0, 20.0, 30.0, 40.0], 3) == 30.0


def test_ipo_manual_override_bypasses_age_gate():
    candles = _ipo_series(breakout_volume=3000)
    t = detect_ipo_base("NSE:MANUAL", candles, listed_on=None, today=TODAY, bypass_age_gate=True)
    assert t is not None
    assert t.meta["age_days"] is None
