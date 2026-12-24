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
        assert detect_ipo_base("NSE:FRESH", candles, listed_on=TODAY - timedelta(days=1), today=TODAY) is None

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
        assert detect_darvas("NSE:FRESH", candles, listed_on=TODAY - timedelta(days=1), today=TODAY) is None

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


class TestFreshIpoBox:
    def test_real_prismoyo_triggers_high_conviction_breakout(self):
        """Real Dec 18-24, 2026 PRISMOYO candles: 5-day IPO breaking tight box on 2.5x volume."""
        from sentinel.strategies import detect_fresh_ipo_box

        candles = [
            _candle(date(2026, 12, 18), 13.50, 16.20, 13.50, 14.68, 816_776_022),
            _candle(date(2026, 12, 21), 15.20, 15.60, 14.51, 15.10, 735_907_694),
            _candle(date(2026, 12, 22), 15.30, 15.70, 14.76, 15.11, 325_089_996),
            _candle(date(2026, 12, 23), 15.15, 15.37, 14.76, 15.07, 204_507_744),
            _candle(date(2026, 12, 24), 15.40, 17.85, 14.93, 17.23, 1_073_255_209),
        ]
        t = detect_fresh_ipo_box("NSE:PRISMOYO", candles, listed_on=date(2026, 12, 18), today=date(2026, 12, 24))
        assert t is not None
        assert t.setup == "fresh_ipo"
        assert t.meta["conviction"] == "high"
        assert t.meta["vol_ratio"] > 2.0
        assert t.meta["pivot"] == 16.20
        assert t.meta["stop"] == 14.93

    def test_real_encube_triggers_watch_for_low_volume_breakout(self):
        """Real Dec 10-24, 2026 ENCUBE candles: 11-day IPO breaking box on light volume -> watch."""
        from sentinel.strategies import detect_fresh_ipo_box

        candles = [
            _candle(date(2026, 12, 10), 945.00, 1026.80, 908.00, 996.75, 54_951_690),
            _candle(date(2026, 12, 11), 991.05, 1014.90, 966.10, 979.70, 13_810_227),
            _candle(date(2026, 12, 14), 1002.00, 1018.00, 963.10, 971.50, 4_366_514),
            _candle(date(2026, 12, 15), 978.40, 992.00, 940.30, 958.70, 3_565_928),
            _candle(date(2026, 12, 16), 955.20, 968.30, 920.05, 930.80, 2_176_485),
            _candle(date(2026, 12, 17), 924.00, 1016.00, 924.00, 991.90, 6_860_453),
            _candle(date(2026, 12, 18), 1000.05, 1009.70, 982.15, 994.35, 1_838_694),
            _candle(date(2026, 12, 21), 996.00, 1051.00, 976.60, 1004.25, 4_505_767),
            _candle(date(2026, 12, 22), 995.00, 1018.00, 983.15, 1008.55, 1_905_864),
            _candle(date(2026, 12, 23), 1016.00, 1079.00, 1004.50, 1034.90, 4_564_683),
            _candle(date(2026, 12, 24), 1040.00, 1116.55, 1021.50, 1103.35, 3_573_881),
        ]
        t = detect_fresh_ipo_box("NSE:ENCUBE", candles, listed_on=date(2026, 12, 10), today=date(2026, 12, 24))
        assert t is not None
        assert t.setup == "fresh_ipo"
        assert t.meta["conviction"] == "watch"
        assert t.meta["vol_ratio"] < 1.5
        assert t.meta["support"] == 1079.00

    def test_fresh_ipo_window_is_2_to_28_days(self):
        from sentinel.strategies import detect_fresh_ipo_box

        candles = [
            _candle(date(2026, 12, 22), 100, 110, 98, 105, 5_000_000),
            _candle(date(2026, 12, 23), 105, 109, 103, 107, 1_500_000),
            _candle(date(2026, 12, 24), 108, 115, 107, 113, 3_500_000),
        ]
        # 2 days old -> triggers
        t_2d = detect_fresh_ipo_box("NSE:DAY2", candles, listed_on=date(2026, 12, 22), today=date(2026, 12, 24))
        assert t_2d is not None and t_2d.meta["age_days"] == 2
        # 29 days old -> outside 2-28d window
        assert detect_fresh_ipo_box("NSE:DAY29", candles, listed_on=date(2026, 11, 25), today=date(2026, 12, 24)) is None


def test_retest_watch_confirms_second_leg_breakout(tmp_path):
    from sentinel.strategies import Trigger
    from sentinel.watches import check_watches, load_watches, register_watches, save_watches

    w_trig = Trigger(
        setup="fresh_ipo",
        symbol="NSE:ENCUBE",
        meta={
            "pivot": 1079.0,
            "support": 1079.0,
            "high": 1116.55,
            "close": 1103.35,
            "box_bottom": 920.05,
            "conviction": "watch",
            "listed_on": date(2026, 12, 10),
        },
    )
    watches = []
    added = register_watches([w_trig], watches, open_keys=set(), today=date(2026, 12, 24))
    assert len(added) == 1

    # Day 1 after watch: pulls back to 1st support (~1085) and holds
    day1_candles = {
        "NSE:ENCUBE": [
            _candle(date(2026, 12, 24), 1040, 1116.55, 1021.5, 1103.35, 3_500_000),
            _candle(date(2026, 12, 28), 1100, 1105, 1082, 1090, 2_000_000),
        ]
    }
    watches, confirmed = check_watches(watches, day1_candles, today=date(2026, 12, 28))
    assert confirmed == []
    assert watches[0].touched_support is True

    # Day 2: breaks above 1116.55 on 2.5x volume -> confirmed 2nd breakout!
    day2_candles = {
        "NSE:ENCUBE": [
            *day1_candles["NSE:ENCUBE"],
            _candle(date(2026, 12, 29), 1095, 1140, 1092, 1132, 7_500_000),
        ]
    }
    watches, confirmed = check_watches(watches, day2_candles, today=date(2026, 12, 29))
    assert watches == []
    assert len(confirmed) == 1
    assert confirmed[0].meta["retest"] is True
    assert confirmed[0].meta["conviction"] == "high"

    save_watches(str(tmp_path), watches)
    assert load_watches(str(tmp_path)) == []
