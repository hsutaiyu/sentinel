"""Daily OHLCV download via yfinance (fresh each run — no cache).

Yahoo rate-limits bursty batch downloads, so we fetch in small sequential
chunks with a polite delay between them. Failures are soft: symbols with no
data are omitted, never crashing the run.
"""

from __future__ import annotations

import logging
import time

from .symbols import to_yahoo

log = logging.getLogger(__name__)

_BATCH = 10  # symbols per yf.download call
_CHUNK_DELAY = 4.0  # seconds between chunks
_RETRIES = 3
_QUOTE_DELAY = 0.15  # seconds between fast_info calls (be polite to Yahoo)


def download_history(ysymbols: list[str], period: str) -> dict:
    """Download daily history in small sequential chunks.

    Returns ``{yahoo_symbol: DataFrame}`` (indexed by date, OHLCV columns).
    Chunks that come back empty are retried with backoff.
    """
    import pandas as pd
    import yfinance as yf

    out: dict = {}
    for i in range(0, len(ysymbols), _BATCH):
        chunk = ysymbols[i : i + _BATCH]
        for attempt in range(1, _RETRIES + 1):
            try:
                df = yf.download(
                    chunk,
                    period=period,
                    interval="1d",
                    group_by="ticker",
                    threads=False,
                    progress=False,
                    auto_adjust=False,
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("chunk download failed (attempt %d/%d): %s", attempt, _RETRIES, exc)
                time.sleep(_CHUNK_DELAY * attempt)
                continue
            multi = isinstance(df.columns, pd.MultiIndex)
            got = 0
            for ys in chunk:
                try:
                    sub = df[ys] if multi else df
                except KeyError:
                    continue
                sub = sub.dropna(subset=["Close"])
                if not sub.empty:
                    out[ys] = sub
                    got += 1
            if got > 0:
                break
            log.warning("chunk of %d symbol(s) returned no data (attempt %d/%d)",
                        len(chunk), attempt, _RETRIES)
            time.sleep(_CHUNK_DELAY * attempt)
        time.sleep(_CHUNK_DELAY)
    return out


def download_candles(symbols: list[str], period: str = "1y") -> dict[str, list[dict]]:
    """Batch-download daily OHLCV for ``symbols``.

    Returns ``{sentinel_symbol: [candle dicts ascending by date]}``. Symbols with
    no data are omitted.
    """
    if not symbols:
        return {}

    unique = sorted(set(symbols))
    tickers = {s: to_yahoo(s) for s in unique}
    downloaded = download_history(list(tickers.values()), period)

    result: dict[str, list[dict]] = {}
    missing: list[str] = []
    for sym, ysym in tickers.items():
        sub = downloaded.get(ysym)
        if sub is None:
            missing.append(sym)
            continue
        result[sym] = [
            {
                "date": idx.date(),
                "open": float(row["Open"]),
                "high": float(row["High"]),
                "low": float(row["Low"]),
                "close": float(row["Close"]),
                "volume": float(row["Volume"] or 0),
            }
            for idx, row in sub.iterrows()
        ]
    log.info("downloaded candles for %d/%d symbol(s)", len(result), len(unique))
    if missing:
        log.warning("no data for %d symbol(s) (skipped): %s", len(missing), ", ".join(missing))
    return result


def download_quotes(symbols: list[str]) -> dict[str, dict[str, float]]:
    """Fetch lightweight quotes (price, 52w range, 50/200d averages) per symbol.

    Returns ``{sentinel_symbol: {last, year_high, year_low, ma50, ma200}}``.
    Used for the momentum universe screen — far lighter than full history, so it
    doesn't trip Yahoo's rate limiter the way 1y history does.
    """
    import yfinance as yf

    def _f(fi, name: str):
        try:
            value = getattr(fi, name)
        except Exception:  # noqa: BLE001 - FastInfo can raise on missing fields
            return None
        return float(value) if value is not None else None

    out: dict[str, dict[str, float]] = {}
    for sym in sorted(set(symbols)):
        ysym = to_yahoo(sym)
        try:
            fi = yf.Ticker(ysym).fast_info
        except Exception as exc:  # noqa: BLE001 - skip bad symbols
            log.warning("quote failed for %s (%s): %s", sym, ysym, exc)
            continue
        q = {
            "last": _f(fi, "last_price"),
            "year_high": _f(fi, "year_high"),
            "year_low": _f(fi, "year_low"),
            "ma50": _f(fi, "fifty_day_average"),
            "ma200": _f(fi, "two_hundred_day_average"),
        }
        if q["last"] is not None:
            out[sym] = q
        time.sleep(_QUOTE_DELAY)
    log.info("downloaded quotes for %d/%d symbol(s)", len(out), len(set(symbols)))
    return out
