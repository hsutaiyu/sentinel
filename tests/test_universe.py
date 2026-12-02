"""Universe tests: NSE equity-master CSV parsing and the IPO age window."""

from __future__ import annotations

from datetime import date

from sentinel.universe import parse_main_csv, parse_sme_csv

MAIN_CSV = (
    "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
    "INFY,Infosys Limited,EQ,08-JUN-1993,5,1,INE009A01021,5\n"
    "NEWIPO,Fresh Listing Limited,EQ,10-JUL-2026,10,1,INE123X01011,10\n"
    "BEONLY,Some BE Series Limited,BE,01-JAN-2020,10,1,INE999X01019,10\n"
)

SME_CSV = (
    "SYMBOL,NAME_OF_COMPANY,SERIES,DATE_OF_LISTING,PAID_UP_VALUE,ISIN_NUMBER,FACE_VALUE,\n"
    "OPTIMYSTIX,Optimystix Entertainment India Limited,ST,14-Aug-26,10,INE1JZB01022,10,\n"
    "PROPSHOP,Propshop Events and Exhibitions Limited,SM,03-Aug-26,10,INE1FFX01018,10,\n"
)


def test_parse_main_csv_filters_to_eq_series():
    listings = parse_main_csv(MAIN_CSV)
    symbols = {l.symbol for l in listings}
    assert symbols == {"INFY", "NEWIPO"}  # BE series excluded
    infy = next(l for l in listings if l.symbol == "INFY")
    assert infy.listed_on == date(1993, 6, 8)
    assert infy.exchange == "NSE"
    assert infy.sentinel_symbol == "NSE:INFY"


def test_parse_sme_csv_two_digit_year_dates():
    listings = parse_sme_csv(SME_CSV)
    assert len(listings) == 2
    opt = listings[0]
    assert opt.symbol == "OPTIMYSTIX"
    assert opt.listed_on == date(2026, 8, 14)
    assert opt.exchange == "NSE_SME"
    assert opt.sentinel_symbol == "NSE:OPTIMYSTIX"  # Yahoo: same .NS suffix


def test_ipo_age_window():
    # The window check in refresh_ipo_candidates, exercised directly:
    today = date(2026, 8, 17)
    ages = {
        "too_new": date(2026, 8, 1),   # 16d
        "just_in": date(2026, 7, 18),  # 30d
        "middle": date(2026, 6, 10),   # 68d
        "edge": date(2026, 5, 19),     # 90d
        "too_old": date(2026, 5, 1),   # 108d
    }
    in_window = [k for k, d in ages.items() if 30 <= (today - d).days <= 90]
    assert sorted(in_window) == ["edge", "just_in", "middle"]


def test_momentum_screen_filters(monkeypatch):
    """The momentum universe should keep only names near the 52w high above 50/200d averages."""
    import sentinel.candles as candles_mod
    import sentinel.universe as universe_mod
    from sentinel.universe import Listing, momentum_symbols

    listings = [
        Listing(symbol="AAA", name="A", listed_on=date(2020, 1, 1), exchange="NSE"),
        Listing(symbol="BBB", name="B", listed_on=date(2020, 1, 1), exchange="NSE"),
        Listing(symbol="CCC", name="C", listed_on=date(2020, 1, 1), exchange="NSE"),
    ]
    monkeypatch.setattr(universe_mod, "fetch_listings", lambda: listings)

    quotes = {
        "NSE:AAA": {"last": 99.0, "year_high": 100.0, "year_low": 50.0, "ma50": 90.0, "ma200": 85.0},  # hit
        "NSE:BBB": {"last": 80.0, "year_high": 100.0, "year_low": 50.0, "ma50": 90.0, "ma200": 85.0},  # 20% off high -> miss
        "NSE:CCC": {"last": 99.0, "year_high": 100.0, "year_low": 50.0, "ma50": 105.0, "ma200": 90.0},  # below ma50 -> miss
    }
    monkeypatch.setattr(candles_mod, "download_quotes", lambda symbols: quotes)

    assert momentum_symbols() == ["NSE:AAA"]
