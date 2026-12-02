"""Universe builder: discover which symbols to scan, free and keyless.

Two auto sources, merged with manual overrides:

- IPO base: NSE equity masters (main board + SME Emerge) carry a listing date;
  symbols listed 30-90 days ago form the daily IPO-base universe (recomputed
  every run from the CSV — no persistence needed).
- Darvas: a weekly momentum scan of 1y daily history across the main board finds
  names near their 52-week high and above the 50/200-day EMAs. The result is
  persisted in ``state/universe.yaml`` so the daily job can scan it all week
  (refreshed at the start of each trading week).

Manual overrides (also in ``state/universe.yaml``) add symbols the auto-builder
missed or exclude ones you don't want.
"""

from __future__ import annotations

import csv
import io
import logging
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import yaml

log = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")

MAIN_EQUITY_URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
SME_EQUITY_URL = "https://archives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    )
}


@dataclass
class Listing:
    symbol: str  # bare tradingsymbol, e.g. "GYFTR"
    name: str
    listed_on: date
    exchange: str  # "NSE" (main board) | "NSE_SME" (Emerge)

    @property
    def sentinel_symbol(self) -> str:
        # Yahoo quotes NSE SME tickers under the same .NS suffix.
        return f"NSE:{self.symbol}"


def parse_main_csv(text: str) -> list[Listing]:
    """Parse the main-board EQUITY_L.csv (series EQ only)."""
    listings = []
    for row in csv.DictReader(io.StringIO(text)):
        row = {k.strip(): v for k, v in row.items()}  # headers carry stray spaces
        if (row.get("SERIES") or "").strip() != "EQ":
            continue
        try:
            listed = datetime.strptime(row["DATE OF LISTING"].strip(), "%d-%b-%Y").date()  # noqa: DTZ007 - date-only parse
        except (KeyError, ValueError):
            continue
        listings.append(
            Listing(
                symbol=row["SYMBOL"].strip(),
                name=(row.get("NAME OF COMPANY") or "").strip(),
                listed_on=listed,
                exchange="NSE",
            )
        )
    return listings


def parse_sme_csv(text: str) -> list[Listing]:
    """Parse the SME Emerge SME_EQUITY_L.csv (DD-Mon-YY dates, SM/ST series)."""
    listings = []
    for row in csv.DictReader(io.StringIO(text)):
        try:
            listed = datetime.strptime(row["DATE_OF_LISTING"].strip(), "%d-%b-%y").date()  # noqa: DTZ007 - date-only parse
        except (KeyError, ValueError):
            continue
        listings.append(
            Listing(
                symbol=row["SYMBOL"].strip(),
                name=(row.get("NAME_OF_COMPANY") or "").strip(),
                listed_on=listed,
                exchange="NSE_SME",
            )
        )
    return listings


def fetch_listings() -> list[Listing]:
    """Download and parse both NSE equity masters."""
    listings: list[Listing] = []
    for url, parser in ((MAIN_EQUITY_URL, parse_main_csv), (SME_EQUITY_URL, parse_sme_csv)):
        try:
            resp = httpx.get(url, headers=_HEADERS, timeout=30, follow_redirects=True)
            resp.raise_for_status()
            parsed = parser(resp.text)
            log.info("fetched %d listing(s) from %s", len(parsed), url.rsplit("/", 1)[-1])
            listings.extend(parsed)
        except Exception as exc:  # noqa: BLE001
            log.error("listing fetch failed for %s: %s", url, exc)
    return listings


def ipo_symbols(
    min_age_days: int = 30,
    max_age_days: int = 90,
    today: date | None = None,
) -> dict[str, date]:
    """Return ``{sentinel_symbol: listed_on}`` for listings in the age window."""
    today = today or datetime.now(IST).date()
    out: dict[str, date] = {}
    for l in fetch_listings():
        age = (today - l.listed_on).days
        if min_age_days <= age <= max_age_days:
            out[l.sentinel_symbol] = l.listed_on
    log.info("IPO universe: %d symbol(s) in the %d-%dd window", len(out), min_age_days, max_age_days)
    return out


def momentum_symbols(near_52w_pct: float = 5.0) -> list[str]:
    """Weekly screen: main-board names near their 52w high and above the 50/200d averages.

    Uses lightweight quotes (year high + 50/200d averages) instead of 1y history,
    so it's ~one request per symbol and doesn't trip Yahoo's rate limiter.
    (50/200-day simple averages stand in for the 50/200 EMA — negligible for a screen.)
    """
    from .candles import download_quotes

    main_board = [l for l in fetch_listings() if l.exchange == "NSE"]
    symbols = [l.sentinel_symbol for l in main_board]
    log.info("momentum scan: fetching quotes for %d symbols", len(symbols))
    quotes = download_quotes(symbols)

    hits: list[str] = []
    for sym, q in quotes.items():
        if None in (q["last"], q["year_high"], q["ma50"], q["ma200"]):
            continue
        if (
            q["last"] >= (1 - near_52w_pct / 100) * q["year_high"]
            and q["last"] > q["ma50"]
            and q["last"] > q["ma200"]
        ):
            hits.append(sym)
    log.info("momentum scan: %d near-high name(s)", len(hits))
    return hits


# --- state file: manual overrides + weekly Darvas list ---


def _load_universe_state(state_dir: str) -> dict:
    path = Path(state_dir) / "universe.yaml"
    if not path.exists():
        return {}
    try:
        return yaml.safe_load(path.read_text()) or {}
    except Exception as exc:  # noqa: BLE001
        log.error("bad universe state %s (%s) — treating as empty", path, exc)
        return {}


def _save_universe_state(state_dir: str, state: dict) -> None:
    path = Path(state_dir) / "universe.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(state, sort_keys=False, default_flow_style=False))


def load_scan_lists(
    state_dir: str,
    momentum_weekday: str = "sun",
    today: date | None = None,
) -> dict[str, tuple[list[str], dict[str, date]]]:
    """Build the scan lists for one run.

    Returns ``{"ipo_base": (symbols, {symbol: listed_on}), "darvas": (symbols, {})}``.

    - ``ipo_base``: auto = today's IPO window, plus ``add`` minus ``exclude``.
    - ``darvas``: the persisted weekly near-high list (refreshed when today is the
      momentum weekday), plus ``add`` minus ``exclude``.
    """
    today = today or datetime.now(IST).date()
    state = _load_universe_state(state_dir)
    add = state.get("add") or {}
    exclude = state.get("exclude") or {}

    ipo_listed = ipo_symbols(today=today)
    if today.strftime("%a").lower() == momentum_weekday.lower():
        darvas_auto = momentum_symbols()
        state["darvas_scan_list"] = darvas_auto
        _save_universe_state(state_dir, state)
    else:
        darvas_auto = state.get("darvas_scan_list") or []

    def _apply(auto_symbols, add_list, excl_list) -> list[str]:
        s = set(auto_symbols)
        s.update(add_list or [])
        s.difference_update(excl_list or [])
        return sorted(s)

    ipo_final = _apply(ipo_listed.keys(), add.get("ipo_base"), exclude.get("ipo_base"))
    darvas_final = _apply(darvas_auto, add.get("darvas"), exclude.get("darvas"))

    return {
        "ipo_base": (ipo_final, {s: ipo_listed[s] for s in ipo_final if s in ipo_listed}),
        "darvas": (darvas_final, {}),
    }
