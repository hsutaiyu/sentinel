"""Translate Sentinel's canonical ``EXCHANGE:TRADINGSYMBOL`` to Yahoo tickers.

  NSE equity  ->  <SYMBOL>.NS      (NSE:INFY   -> INFY.NS)
  BSE equity  ->  <SCRIPCODE>.BO   (BSE:500325 -> 500325.BO)
  Indices     ->  special ^ codes  (NSE:NIFTY 50 -> ^NSEI)

Indices don't follow the suffix rule on Yahoo, so they're mapped explicitly.
Extend ``INDEX_MAP`` as you add index rules.
"""

from __future__ import annotations

INDEX_MAP: dict[str, str] = {
    "NSE:NIFTY 50": "^NSEI",
    "NSE:NIFTY BANK": "^NSEBANK",
    "NSE:NIFTY FIN SERVICE": "^CNXFIN",
    "NSE:NIFTY IT": "^CNXIT",
    "NSE:INDIA VIX": "^INDIAVIX",
    "BSE:SENSEX": "^BSESN",
}


def to_yahoo(symbol: str) -> str:
    symbol = symbol.strip().upper()
    if symbol in INDEX_MAP:
        return INDEX_MAP[symbol]
    exchange, sep, tradingsymbol = symbol.partition(":")
    if not sep:
        return symbol  # already a Yahoo ticker
    if exchange == "NSE":
        return f"{tradingsymbol}.NS"
    if exchange == "BSE":
        return f"{tradingsymbol}.BO"
    return tradingsymbol
