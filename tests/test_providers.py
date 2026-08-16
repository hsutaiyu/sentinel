"""Tests for the Yahoo provider: symbol mapping + tick emission (offline)."""

from sentinel.providers.symbols import to_yahoo
from sentinel.providers.yahoo import YahooProvider


def test_to_yahoo_equities_and_indices():
    assert to_yahoo("NSE:INFY") == "INFY.NS"
    assert to_yahoo("nse:infy") == "INFY.NS"          # case-insensitive
    assert to_yahoo("BSE:500325") == "500325.BO"
    assert to_yahoo("NSE:NIFTY 50") == "^NSEI"        # index special-case
    assert to_yahoo("AAPL") == "AAPL"                 # already a yahoo ticker


class _FakeFastInfo:
    def __init__(self, last, prev, open_):
        self.last_price = last
        self.previous_close = prev
        self.open = open_


class _FakeTicker:
    def __init__(self, fast_info):
        self.fast_info = fast_info


class _FakeYF:
    """Stand-in for the yfinance module."""

    def __init__(self, quotes):
        self._quotes = quotes  # {yahoo_symbol: _FakeFastInfo}

    def Ticker(self, ysym):  # noqa: N802 - mirror yfinance's API
        return _FakeTicker(self._quotes[ysym])


def test_yahoo_poll_emits_normalized_tick():
    ticks = []
    provider = YahooProvider()
    provider._symbols = ["NSE:INFY"]
    provider._on_tick = ticks.append

    fake = _FakeYF({"INFY.NS": _FakeFastInfo(last=1523.4, prev=1500.0, open_=1510.0)})
    provider._poll_once(fake)

    assert len(ticks) == 1
    assert ticks[0] == {
        "instrument": "NSE:INFY",
        "ltp": 1523.4,
        "prev_close": 1500.0,
        "day_open": 1510.0,
    }


def test_yahoo_poll_skips_symbol_on_error():
    ticks = []
    provider = YahooProvider()
    provider._symbols = ["NSE:INFY"]
    provider._on_tick = ticks.append

    class _Boom:
        def Ticker(self, ysym):  # noqa: N802
            raise RuntimeError("network down")

    provider._poll_once(_Boom())  # must not raise
    assert ticks == []
