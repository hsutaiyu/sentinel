"""Research tools exposed to the DeepSeek AI Trader during its timed session.

Provides instant access to Sentinel's downloaded OHLCV candles, live company
fundamentals via yfinance, keyless internet search (Google News RSS + DuckDuckGo
HTML), and a safe readable webpage fetcher — all strictly bounded by the caller's
wall-clock timeout.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote, urlparse

import httpx

from .symbols import to_yahoo

log = logging.getLogger(__name__)

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_PAGE_CHARS = 4_000


class _TextExtractor(HTMLParser):
    """Lightweight stdlib HTML-to-text extractor that skips scripts and styles."""

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "noscript", "svg"):
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript", "svg") and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4"):
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            text = data.strip()
            if text:
                self._parts.append(text + " ")

    def get_text(self) -> str:
        raw = "".join(self._parts)
        raw = re.sub(r"[ \t]+", " ", raw)
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        return raw.strip()


def _is_safe_public_url(url: str) -> bool:
    """Reject non-HTTP(S) schemes and private/loopback/link-local hosts (SSRF guard)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            return False
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            return False
    return True


def get_stock_candles(
    candles: dict[str, list[dict]],
    symbol: str,
    days: int = 40,
) -> dict[str, Any]:
    """Return recent daily OHLCV bars for a symbol from Sentinel's downloaded data."""
    sym = symbol.strip().upper()
    if ":" not in sym:
        sym = f"NSE:{sym}"
    bars = candles.get(sym)
    if not bars:
        return {"symbol": sym, "error": "no candles available for this symbol"}
    limit = max(1, min(int(days), 120))
    tail = bars[-limit:]
    return {
        "symbol": sym,
        "count": len(tail),
        "candles": [
            {
                "date": b["date"].isoformat(),
                "open": round(b["open"], 2),
                "high": round(b["high"], 2),
                "low": round(b["low"], 2),
                "close": round(b["close"], 2),
                "volume": int(b["volume"]),
            }
            for b in tail
        ],
    }


def get_stock_fundamentals(symbol: str, timeout: float = 12.0) -> dict[str, Any]:
    """Fetch company profile & key fundamentals via yfinance."""
    import yfinance as yf

    sym = symbol.strip().upper()
    if ":" not in sym:
        sym = f"NSE:{sym}"
    ysym = to_yahoo(sym)
    try:
        ticker = yf.Ticker(ysym)
        info = ticker.info or {}
    except Exception as exc:  # noqa: BLE001
        log.warning("fundamentals fetch failed for %s: %s", sym, exc)
        return {"symbol": sym, "error": f"fundamentals unavailable: {exc}"}

    summary = (info.get("longBusinessSummary") or "")[:600]
    keys = (
        "longName",
        "sector",
        "industry",
        "marketCap",
        "trailingPE",
        "forwardPE",
        "priceToBook",
        "revenueGrowth",
        "earningsGrowth",
        "profitMargins",
        "returnOnEquity",
        "debtToEquity",
        "fiftyTwoWeekHigh",
        "fiftyTwoWeekLow",
        "averageVolume",
    )
    out: dict[str, Any] = {"symbol": sym, "yahoo_ticker": ysym}
    for k in keys:
        if info.get(k) is not None:
            out[k] = info[k]
    if summary:
        out["summary"] = summary
    return out


def _search_google_news(query: str, max_results: int, timeout: float) -> list[dict[str, str]]:
    url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en"
    resp = httpx.get(url, headers={"User-Agent": _UA}, timeout=timeout, follow_redirects=True)
    resp.raise_for_status()
    root = ET.fromstring(resp.text)
    items: list[dict[str, str]] = []
    for item in root.findall(".//item")[:max_results]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip()
        source = (item.findtext("source") or "").strip()
        if title:
            items.append(
                {
                    "title": title,
                    "source": source,
                    "published": pub_date,
                    "url": link,
                }
            )
    return items


class _DDGResultParser(HTMLParser):
    """Parse DuckDuckGo HTML search result links and snippets."""

    def __init__(self, limit: int) -> None:
        super().__init__()
        self._limit = limit
        self.results: list[dict[str, str]] = []
        self._in_title = False
        self._in_snippet = False
        self._cur: dict[str, str] = {}
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and "result__a" in cls:
            href = attr_map.get("href") or ""
            # Unwrap DuckDuckGo redirect URLs (?uddg=...)
            if "uddg=" in href:
                qs = parse_qs(urlparse(href).query)
                if qs.get("uddg"):
                    href = unquote(qs["uddg"][0])
            self._cur = {"title": "", "url": href, "snippet": ""}
            self._buf = []
            self._in_title = True
        elif "result__snippet" in cls:
            self._buf = []
            self._in_snippet = True

    def handle_endtag(self, tag: str) -> None:
        if self._in_title and tag == "a":
            self._cur["title"] = "".join(self._buf).strip()
            self._in_title = False
            if self._cur["title"] and len(self.results) < self._limit:
                self.results.append(self._cur)
        elif self._in_snippet and tag in ("a", "div", "span"):
            if self.results:
                self.results[-1]["snippet"] = "".join(self._buf).strip()
            self._in_snippet = False

    def handle_data(self, data: str) -> None:
        if self._in_title or self._in_snippet:
            self._buf.append(data)


def _search_duckduckgo(query: str, max_results: int, timeout: float) -> list[dict[str, str]]:
    url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
    resp = httpx.get(url, headers={"User-Agent": _UA}, timeout=timeout, follow_redirects=True)
    resp.raise_for_status()
    parser = _DDGResultParser(limit=max_results)
    parser.feed(resp.text)
    return parser.results


def web_search(query: str, max_results: int = 5, timeout: float = 12.0) -> dict[str, Any]:
    """Search the live internet (Google News India RSS + DuckDuckGo web results)."""
    limit = max(1, min(int(max_results), 8))
    news: list[dict[str, str]] = []
    web: list[dict[str, str]] = []
    errors: list[str] = []

    try:
        news = _search_google_news(query, limit, timeout=min(timeout, 10.0))
    except Exception as exc:  # noqa: BLE001
        errors.append(f"news: {exc}")

    try:
        web = _search_duckduckgo(query, limit, timeout=min(timeout, 10.0))
    except Exception as exc:  # noqa: BLE001
        errors.append(f"web: {exc}")

    out: dict[str, Any] = {"query": query, "news": news, "web": web}
    if errors and not news and not web:
        out["error"] = "; ".join(errors)
    return out


def fetch_webpage(url: str, timeout: float = 12.0) -> dict[str, Any]:
    """Fetch a public HTTP(S) page and return clean readable text (capped)."""
    if not _is_safe_public_url(url):
        return {"url": url, "error": "blocked: URL must be a public http(s) host"}
    try:
        resp = httpx.get(
            url,
            headers={"User-Agent": _UA, "Accept": "text/html,application/xhtml+xml,text/plain"},
            timeout=timeout,
            follow_redirects=True,
        )
        resp.raise_for_status()
        if not _is_safe_public_url(str(resp.url)):
            return {"url": url, "error": "blocked: redirected to a non-public host"}
        ctype = resp.headers.get("content-type", "")
        if "html" in ctype or "<html" in resp.text[:500].lower():
            extractor = _TextExtractor()
            extractor.feed(resp.text)
            text = extractor.get_text()
        else:
            text = resp.text.strip()
        if len(text) > _MAX_PAGE_CHARS:
            text = text[:_MAX_PAGE_CHARS] + "\n...[truncated]"
        return {"url": str(resp.url), "text": text}
    except Exception as exc:  # noqa: BLE001
        return {"url": url, "error": f"fetch failed: {exc}"}
