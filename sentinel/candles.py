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


def download_history(ysymbols: list[str], period: str) -> dict:
    """Download daily history in small sequential chunks.

    Returns ``{yahoo_symbol: DataFrame}`` (indexed by date, OHLCV columns).
    Chunks that come back empty are retried with backoff.
    """
    import pandas as pd
    import yfinance as yf

    out: dict = {}
    total = len(ysymbols)
    for i in range(0, total, _BATCH):
        pending = list(ysymbols[i : i + _BATCH])
        for attempt in range(1, _RETRIES + 1):
            try:
                df = yf.download(
                    pending,
                    period=period,
                    interval="1d",
                    group_by="ticker",
                    threads=False,
                    progress=False,
                    auto_adjust=False,
                )
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "chunk download failed for %d symbol(s) (attempt %d/%d): %s",
                    len(pending),
                    attempt,
                    _RETRIES,
                    exc,
                )
                if attempt < _RETRIES:
                    time.sleep(_CHUNK_DELAY * attempt)
                continue
            multi = isinstance(df.columns, pd.MultiIndex)
            still_missing: list[str] = []
            for ys in pending:
                try:
                    sub = df[ys] if multi else df
                except KeyError:
                    still_missing.append(ys)
                    continue
                sub = sub.dropna(subset=["Close"])
                if not sub.empty:
                    out[ys] = sub
                else:
                    still_missing.append(ys)
            if not still_missing:
                break
            log.warning(
                "%d/%d symbol(s) returned no data (attempt %d/%d)",
                len(still_missing),
                len(pending),
                attempt,
                _RETRIES,
            )
            pending = still_missing
            if attempt < _RETRIES:
                time.sleep(_CHUNK_DELAY * attempt)
        if i + _BATCH < total:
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

