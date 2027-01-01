"""Universe builder: discover which symbols to scan, free and keyless.

The default watchlist covers recent main-board NSE listings **up to ~4 months
old (2–120 days)**, with each setup applying its own configured age window from
``rules/*.yaml`` (e.g. 2–28d for Fresh IPO Mini-Box, 2–120d for IPO Base and
Darvas Box). SME Emerge names are excluded. The NSE equity master carries the
listing date, so the window is recomputed every run from the CSV.

Manual overrides (in ``state/universe.yaml``) add symbols the window missed or
exclude ones you don't want, per setup.
"""

from __future__ import annotations

import csv
import io
import logging
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import yaml

log = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")

MAIN_EQUITY_URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"

# Recent listings up to ~4 months old (2 days through 120 days).
NEW_LISTING_MIN_AGE_DAYS = 2
NEW_LISTING_MAX_AGE_DAYS = 120

DEFAULT_SETUPS = ("fresh_ipo", "ipo_base", "darvas")

_FETCH_RETRIES = 3
_RETRY_DELAY = 2.0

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
    """Parse the main-board EQUITY_L.csv (EQ and BE delivery series)."""
    listings = []
    for row in csv.DictReader(io.StringIO(text)):
        row = {k.strip(): v for k, v in row.items()}  # headers carry stray spaces
        if (row.get("SERIES") or "").strip() not in ("EQ", "BE"):
            continue
        try:
            listed = datetime.strptime(
                row["DATE OF LISTING"].strip(), "%d-%b-%Y"
            ).replace(tzinfo=IST).date()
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


class ScanLists(dict[str, tuple[list[str], dict[str, date]]]):
    """Dict of per-setup scan lists with metadata about the NSE fetch and manual overrides."""

    def __init__(
        self,
        *args,
        nse_ok: bool = True,
        manual_adds: dict[str, set[str]] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.nse_ok = nse_ok
        self.manual_adds: dict[str, set[str]] = manual_adds or {}


def fetch_listings() -> list[Listing]:
    """Download and parse the main-board NSE equity master (SME is excluded).

    Retries transient HTTP/network failures with linear backoff.
    """
    for attempt in range(1, _FETCH_RETRIES + 1):
        try:
            resp = httpx.get(MAIN_EQUITY_URL, headers=_HEADERS, timeout=30, follow_redirects=True)
            resp.raise_for_status()
            listings = parse_main_csv(resp.text)
            if listings:
                log.info(
                    "fetched %d listing(s) from %s",
                    len(listings),
                    MAIN_EQUITY_URL.rsplit("/", 1)[-1],
                )
                return listings
            log.warning(
                "listing CSV returned 0 EQ rows (attempt %d/%d)", attempt, _FETCH_RETRIES
            )
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "listing fetch failed for %s (attempt %d/%d): %s",
                MAIN_EQUITY_URL,
                attempt,
                _FETCH_RETRIES,
                exc,
            )
        if attempt < _FETCH_RETRIES:
            time.sleep(_RETRY_DELAY * attempt)
    log.error("listing fetch failed after %d attempt(s)", _FETCH_RETRIES)
    return []


def _filter_by_age(
    all_listed: dict[str, date],
    min_age_days: int,
    max_age_days: int,
    today: date,
) -> dict[str, date]:
    return {
        sym: listed_on
        for sym, listed_on in all_listed.items()
        if min_age_days <= (today - listed_on).days <= max_age_days
    }


def new_listing_symbols(
    min_age_days: int = NEW_LISTING_MIN_AGE_DAYS,
    max_age_days: int = NEW_LISTING_MAX_AGE_DAYS,
    today: date | None = None,
) -> dict[str, date]:
    """Return ``{sentinel_symbol: listed_on}`` for main-board listings in the age window."""
    today = today or datetime.now(IST).date()
    all_listed = {l.sentinel_symbol: l.listed_on for l in fetch_listings() if l.exchange == "NSE"}
    out = _filter_by_age(all_listed, min_age_days, max_age_days, today)
    log.info(
        "new-listing universe: %d symbol(s) in the %d-%dd window",
        len(out),
        min_age_days,
        max_age_days,
    )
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


def load_scan_lists(
    state_dir: str,
    today: date | None = None,
    age_windows: dict[str, tuple[int, int]] | None = None,
) -> ScanLists:
    """Build the scan lists for one run.

    Returns a ``ScanLists`` mapping ``{"ipo_base": (symbols, {symbol: listed_on}),
    "darvas": (symbols, {symbol: listed_on})}``, with ``nse_ok`` and ``manual_adds``
    metadata attached.

    Each setup's age window defaults to 90-120 days unless overridden via
    ``age_windows`` (typically read from ``rules/*.yaml``). Manual ``add``
    overrides inherit their real listing date when present in the NSE master and
    are recorded in ``manual_adds`` so detectors bypass the age gate for them.
    """
    today = today or datetime.now(IST).date()
    state = _load_universe_state(state_dir)
    add = state.get("add") or {}
    exclude = state.get("exclude") or {}
    windows = age_windows or {}

    listings = fetch_listings()
    nse_ok = bool(listings)
    all_listed = {l.sentinel_symbol: l.listed_on for l in listings if l.exchange == "NSE"}

    default_window = (NEW_LISTING_MIN_AGE_DAYS, NEW_LISTING_MAX_AGE_DAYS)
    setup_names = list(dict.fromkeys([*DEFAULT_SETUPS, *windows.keys()]))
    result: dict[str, tuple[list[str], dict[str, date]]] = {}
    manual_adds: dict[str, set[str]] = {}

    for setup in setup_names:
        min_age, max_age = windows.get(setup, default_window)
        in_window = _filter_by_age(all_listed, min_age, max_age, today)
        add_set = set(add.get(setup) or [])
        excl_set = set(exclude.get(setup) or [])
        s = (set(in_window) | add_set) - excl_set
        listed_map = {sym: all_listed[sym] for sym in s if sym in all_listed}
        result[setup] = (sorted(s), listed_map)
        manual_adds[setup] = add_set - excl_set
        log.info(
            "%s universe: %d symbol(s) (%d-%dd window, +%d manual, -%d excluded)",
            setup,
            len(s),
            min_age,
            max_age,
            len(manual_adds[setup]),
            len(excl_set),
        )

    return ScanLists(result, nse_ok=nse_ok, manual_adds=manual_adds)
