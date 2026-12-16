"""Universe builder: discover which symbols to scan, free and keyless.

The watchlist is one shared universe of recent listings: NSE main-board symbols
listed 90-120 days ago (~3-4 months old). SME Emerge names are excluded. The NSE
equity master carries the listing date, so the window is recomputed every run
from the CSV — no persistence needed. Both setups (IPO base + Darvas box) scan it.

Manual overrides (in ``state/universe.yaml``) add symbols the window missed or
exclude ones you don't want, per setup.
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

# ~3-4 months old: 3 months ≈ 90 days, 4 months ≈ 120 days.
NEW_LISTING_MIN_AGE_DAYS = 90
NEW_LISTING_MAX_AGE_DAYS = 120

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
    exchange: str  # "NSE" (main board) — SME ("NSE_SME") is filtered out

    @property
    def sentinel_symbol(self) -> str:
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


def fetch_listings() -> list[Listing]:
    """Download and parse the main-board NSE equity master (SME is excluded)."""
    listings: list[Listing] = []
    try:
        resp = httpx.get(MAIN_EQUITY_URL, headers=_HEADERS, timeout=30, follow_redirects=True)
        resp.raise_for_status()
        listings = parse_main_csv(resp.text)
        log.info("fetched %d listing(s) from %s", len(listings), MAIN_EQUITY_URL.rsplit("/", 1)[-1])
    except Exception as exc:  # noqa: BLE001
        log.error("listing fetch failed for %s: %s", MAIN_EQUITY_URL, exc)
    return listings


def new_listing_symbols(
    min_age_days: int = NEW_LISTING_MIN_AGE_DAYS,
    max_age_days: int = NEW_LISTING_MAX_AGE_DAYS,
    today: date | None = None,
) -> dict[str, date]:
    """Return ``{sentinel_symbol: listed_on}`` for main-board listings in the age window."""
    today = today or datetime.now(IST).date()
    out: dict[str, date] = {}
    for l in fetch_listings():
        if l.exchange != "NSE":  # main board only — SME names never enter the watchlist
            continue
        age = (today - l.listed_on).days
        if min_age_days <= age <= max_age_days:
            out[l.sentinel_symbol] = l.listed_on
    log.info("new-listing universe: %d symbol(s) in the %d-%dd window", len(out), min_age_days, max_age_days)
    return out


# --- state file: manual overrides ---


def _load_universe_state(state_dir: str) -> dict:
    path = Path(state_dir) / "universe.yaml"
    if not path.exists():
        return {}
    try:
        return yaml.safe_load(path.read_text()) or {}
    except Exception as exc:  # noqa: BLE001
        log.error("bad universe state %s (%s) — treating as empty", path, exc)
        return {}


def load_scan_lists(state_dir: str, today: date | None = None) -> dict[str, tuple[list[str], dict[str, date]]]:
    """Build the scan lists for one run.

    Returns ``{"ipo_base": (symbols, {symbol: listed_on}), "darvas": (symbols, {symbol: listed_on})}``.

    Both setups scan the same new-listing universe (90-120 day window), each with
    its own ``add`` / ``exclude`` manual overrides.
    """
    today = today or datetime.now(IST).date()
    state = _load_universe_state(state_dir)
    add = state.get("add") or {}
    exclude = state.get("exclude") or {}

    listed = new_listing_symbols(today=today)

    def _apply(add_list, excl_list) -> tuple[list[str], dict[str, date]]:
        s = set(listed)
        s.update(add_list or [])
        s.difference_update(excl_list or [])
        return sorted(s), {sym: listed[sym] for sym in s if sym in listed}

    return {
        "ipo_base": _apply(add.get("ipo_base"), exclude.get("ipo_base")),
        "darvas": _apply(add.get("darvas"), exclude.get("darvas")),
    }
