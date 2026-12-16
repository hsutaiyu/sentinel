# Sentinel — Next Steps

Pick-up guide for continuing the build. Sentinel is a **watcher only** (no order
placement): a daily EOD batch job that checks two mechanical NSE setups and
alerts a shared Telegram group, with auto-tracked positions.

## Current state (v2)

- **Daily EOD runner** — `python -m sentinel` (one-shot): universe → fresh daily
  candles → entry detectors → position tracker → Telegram. No server, no
  dashboard, no SQLite, no Kite.
- **Two setups** (`rules/*.yaml`, defaults from the setup sheets), both scanning
  the same new-listing watchlist (90–120 days old):
  - `ipo_base_breakout`: tight base + volume dry-up, close above post-listing
    peak on 2×+ base volume.
  - `darvas_box`: near post-listing high, above 20/50 EMA (scaled down from the
    sheet's 50/200 — new listings lack the history), box top/bottom each holding
    3 sessions, close above top on 1.5×+ 20d volume.
- **Auto-track** (`positions.py`) — entries auto-open a position and, each day,
  the tracker raises stops / flags exits per the sheets (IPO: trail 20-day EMA +
  exit-inside-base; Darvas: move stop to new box floor).
- **Universe** (`universe.py`) — one shared watchlist of NSE main-board listings
  aged 90–120 days (SME excluded), rebuilt daily from the NSE equity master;
  manual `add`/`exclude` per setup in `state/universe.yaml`.
- **Friendly group alerts** (`alerts.py`) — warm, collective voice, actionable
  levels, emoji signposts.
- **Free deploy** — GitHub Actions cron (`.github/workflows/sentinel.yml`),
  state persisted in git (`state/*.yaml`).
- **Tests** — 32 passing (`.venv/bin/python -m pytest`).

## Run it

```bash
cd /Users/hans/Personal/sentinel
source .venv/bin/activate           # Python 3.12
python -m sentinel --no-send        # dry run (compute + persist state, no sends)
python -m sentinel                  # real run (sends Telegram)
```

## Prioritized next steps

1. **Backtest harness** — replay cached history to sanity-check `volume_mult`,
   `buffer_pct`, `range_max_pct`, and `trail_ema` against historical triggers
   before tuning.
2. **NSE holiday calendar** — the Mon–Fri cron also fires on trading holidays;
   detectors just find no new data, but a holiday list would keep runs/logs
   honest and skip wasted work.
3. **More setups** — the architecture is parameterized; add a third `rules/*.yaml`
   when your friend shares a new sheet.
4. **Robustness** — add retry/backoff around yfinance and around the NSE listing
   CSV fetch (a failed fetch leaves that day's watchlist empty).
5. **Turso (optional)** — if the git-committed `state/` history ever feels noisy,
   swap in Turso's free SQLite-over-HTTP for state persistence.

## Known constraints

- Yahoo data is ~15-min delayed and `yfinance` is unofficial — fine for daily/EOD,
  not intraday.
- The Darvas EMA pair (20/50) is a scaled-down stand-in for the sheet's 50/200,
  chosen because 3–4 month-old listings have fewer than 100 sessions of history;
  revisit when the age window widens.
- GitHub cron can lag 10–30 min — immaterial for post-close swing setups.
