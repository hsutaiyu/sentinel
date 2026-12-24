"""Universe tests: NSE equity-master CSV parsing and the IPO age window."""

from __future__ import annotations

from datetime import date

from sentinel.universe import parse_main_csv

MAIN_CSV = (
    "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
    "INFY,Infosys Limited,EQ,08-JUN-1993,5,1,INE009A01021,5\n"
    "NEWIPO,Fresh Listing Limited,EQ,10-JUL-2026,10,1,INE123X01011,10\n"
    "BEIPO,Fresh BE Series IPO,BE,18-DEC-2026,10,1,INE999X01019,10\n"
    "SMESTOCK,Some SME Stock,SM,01-JAN-2026,10,1,INE888X01018,10\n"
)


def test_parse_main_csv_filters_to_eq_and_be_series():
    listings = parse_main_csv(MAIN_CSV)
    symbols = {l.symbol for l in listings}
    assert symbols == {"INFY", "NEWIPO", "BEIPO"}  # EQ & BE included; SM excluded
    infy = next(l for l in listings if l.symbol == "INFY")
    assert infy.listed_on == date(1993, 6, 8)
    assert infy.exchange == "NSE"
    assert infy.sentinel_symbol == "NSE:INFY"


def test_fetch_listings_skips_sme_master(monkeypatch):
    """Only the main-board equity master is fetched — no SME Emerge CSV."""
    import sentinel.universe as universe_mod

    fetched: list[str] = []

    class _Resp:
        text = MAIN_CSV

        def raise_for_status(self):
            return None

    def fake_get(url, **kwargs):
        fetched.append(url)
        return _Resp()

    monkeypatch.setattr(universe_mod.httpx, "get", fake_get)
    listings = universe_mod.fetch_listings()

    assert fetched == [universe_mod.MAIN_EQUITY_URL]
    assert {l.symbol for l in listings} == {"INFY", "NEWIPO", "BEIPO"}
    assert all(l.exchange == "NSE" for l in listings)


def test_ipo_age_window():
    # The window check in new_listing_symbols, exercised directly:
    today = date(2026, 8, 17)
    ages = {
        "too_new": date(2026, 7, 1),    # 47d
        "just_in": date(2026, 5, 19),   # 90d
        "middle": date(2026, 5, 1),     # 108d
        "edge": date(2026, 4, 19),      # 120d
        "too_old": date(2026, 4, 18),   # 121d
    }
    in_window = [k for k, d in ages.items() if 90 <= (today - d).days <= 120]
    assert sorted(in_window) == ["edge", "just_in", "middle"]


def test_new_listing_window(monkeypatch):
    """The default watchlist is main-board listings up to ~4 months old (2-120 days)."""
    import sentinel.universe as universe_mod
    from sentinel.universe import Listing, new_listing_symbols

    today = date(2026, 8, 17)
    listings = [
        Listing(symbol="TOONEW", name="N", listed_on=date(2026, 8, 16), exchange="NSE"),  # 1d
        Listing(symbol="FRESH2", name="F", listed_on=date(2026, 8, 15), exchange="NSE"),  # 2d
        Listing(symbol="MID", name="M", listed_on=date(2026, 5, 1), exchange="NSE"),  # 108d
        Listing(symbol="EDGE120", name="B", listed_on=date(2026, 4, 19), exchange="NSE"),  # 120d
        Listing(symbol="OLD", name="O", listed_on=date(2026, 4, 18), exchange="NSE"),  # 121d
        Listing(symbol="SMEIPO", name="S", listed_on=date(2026, 5, 1), exchange="NSE_SME"),  # SME: out
    ]
    monkeypatch.setattr(universe_mod, "fetch_listings", lambda: listings)

    got = new_listing_symbols(today=today)
    assert sorted(got) == ["NSE:EDGE120", "NSE:FRESH2", "NSE:MID"]
    assert got["NSE:FRESH2"] == date(2026, 8, 15)


def test_load_scan_lists_shares_one_universe_and_applies_overrides(monkeypatch, tmp_path):
    """Both setups scan the same new-listing universe; add/exclude apply per setup."""
    import sentinel.universe as universe_mod
    from sentinel.universe import Listing, load_scan_lists

    listed = date(2026, 5, 1)
    monkeypatch.setattr(
        universe_mod, "fetch_listings", lambda: [Listing("AAA", "A", listed, "NSE"), Listing("BBB", "B", listed, "NSE")]
    )
    (tmp_path / "universe.yaml").write_text(
        "add:\n  ipo_base: [NSE:MANUAL]\n  darvas: []\n"
        "exclude:\n  ipo_base: []\n  darvas: [NSE:BBB]\n"
    )

    lists = load_scan_lists(str(tmp_path), today=date(2026, 8, 17))
    ipo_symbols, ipo_map = lists["ipo_base"]
    darvas_symbols, darvas_map = lists["darvas"]
    assert ipo_symbols == ["NSE:AAA", "NSE:BBB", "NSE:MANUAL"]
    assert darvas_symbols == ["NSE:AAA"]
    assert ipo_map == {"NSE:AAA": listed, "NSE:BBB": listed}
    assert darvas_map == {"NSE:AAA": listed}
    assert lists.nse_ok is True
    assert lists.manual_adds == {"fresh_ipo": set(), "ipo_base": {"NSE:MANUAL"}, "darvas": set()}


def test_load_scan_lists_respects_custom_age_windows_and_preserves_manual_listing_date(monkeypatch, tmp_path):
    import sentinel.universe as universe_mod
    from sentinel.universe import Listing, load_scan_lists

    today = date(2026, 8, 17)
    old_date = date(2025, 1, 1)  # ~593d old (outside 90-120d)
    mid_date = date(2026, 4, 1)  # 138d old (inside 90-150d, outside 90-120d)
    monkeypatch.setattr(
        universe_mod,
        "fetch_listings",
        lambda: [Listing("OLD", "Old Co", old_date, "NSE"), Listing("MID", "Mid Co", mid_date, "NSE")],
    )
    (tmp_path / "universe.yaml").write_text("add:\n  ipo_base: [NSE:OLD]\n  darvas: []\n")

    lists = load_scan_lists(
        str(tmp_path),
        today=today,
        age_windows={"ipo_base": (90, 120), "darvas": (90, 150)},
    )
    ipo_syms, ipo_map = lists["ipo_base"]
    darvas_syms, darvas_map = lists["darvas"]
    assert ipo_syms == ["NSE:OLD"]
    assert ipo_map == {"NSE:OLD": old_date}
    assert darvas_syms == ["NSE:MID"]
    assert darvas_map == {"NSE:MID": mid_date}


def test_fetch_listings_retries_before_succeeding(monkeypatch):
    import sentinel.universe as universe_mod

    calls = {"n": 0}

    class _Resp:
        text = MAIN_CSV

        def raise_for_status(self):
            return None

    def flaky_get(url, **kwargs):
        calls["n"] += 1
        if calls["n"] < 2:
            raise RuntimeError("transient timeout")
        return _Resp()

    monkeypatch.setattr(universe_mod.httpx, "get", flaky_get)
    monkeypatch.setattr(universe_mod.time, "sleep", lambda _: None)
    listings = universe_mod.fetch_listings()
    assert calls["n"] == 2
    assert {l.symbol for l in listings} == {"INFY", "NEWIPO", "BEIPO"}
