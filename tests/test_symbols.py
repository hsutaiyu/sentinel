"""Symbol-mapping tests: Sentinel canonical symbols -> Yahoo tickers."""

from sentinel.symbols import to_yahoo


def test_to_yahoo_equities_and_indices():
    assert to_yahoo("NSE:INFY") == "INFY.NS"
    assert to_yahoo("nse:infy") == "INFY.NS"  # case-insensitive
    assert to_yahoo("BSE:500325") == "500325.BO"
    assert to_yahoo("NSE:NIFTY 50") == "^NSEI"  # index special-case
    assert to_yahoo("AAPL") == "AAPL"  # already a yahoo ticker
