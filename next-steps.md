# Sentinel — Next Steps

Pick-up guide for continuing the build. Sentinel is a **watcher only** (no order
placement): a daily EOD batch job that checks two mechanical NSE setups and
alerts a shared Telegram group, with auto-tracked positions.

## Current state (v3 — Paper Trading Lab)

- **Daily EOD runner** — `python -m sentinel` (one-shot): universe → fresh daily
  candles → entry detectors → position tracker → paper ledger → Telegram. No
  server, no dashboard, no SQLite, no Kite required.
- **Two setups** (`rules/*.yaml`, defaults from the setup sheets), both scanning
  the new-listing watchlist (90–120 days old by default, configurable in YAML):
  - `ipo_base_breakout`: tight base + volume dry-up, close above post-listing
    peak on 2×+ base volume.
  - `darvas_box`: near post-listing high, above SMA-seeded 20/50 EMA, box
    top/bottom each holding 3 sessions, close above top on 1.5×+ 20d volume.
- **Paper trading lab** (`paper.py`, `positions.py`, `alerts.py`) — simulates a
  ₹10,000 buy per breakout out of a ₹1,00,000 virtual portfolio, computes
  realistic gap-aware stop fills and realized/unrealized P&L, links each alert to
  TradingView, and posts a **Friday Weekly Scorecard** comparing both setups.
- **Hardened & holiday-aware** — NSE CSV retries, partial-chunk `yfinance`
  retries, `last_candle_date` holiday/duplicate guard (immune to GitHub Actions
  cron lag), atomic state writes, HTML-escaped tickers, and `--doctor` /
  `--scorecard` CLI modes.
- **Free deploy** — GitHub Actions cron (`.github/workflows/sentinel.yml`) at
  16:15 IST, state persisted in git (`state/*.yaml`).

## Run it

```bash
cd /Users/hans/Personal/sentinel
source .venv/bin/activate           # Python 3.12
python -m sentinel --doctor         # check rules, state, Telegram, NSE, yfinance
python -m sentinel --scorecard --no-send  # preview paper scorecard
python -m sentinel --no-send        # dry run (compute + persist state, no sends)
python -m sentinel                  # real run (sends Telegram)
```

## Prioritized next steps

1. **Backtest harness** — replay cached history to sanity-check `volume_mult`,
   `buffer_pct`, `range_max_pct`, and `trail_ema` against historical triggers
   before tuning.
2. **More setups** — the architecture is parameterized; add a third `rules/*.yaml`
   when your friend shares a new sheet.
3. **Optional local `kite-cli` adapter** — pluggable `--source kite` for local
   official NSE candles, 15:15 IST pre-close preview, or dry-run Zerodha alert
   sync (requires daily interactive `kite auth login`).
4. **Turso (optional)** — if the git-committed `state/` history ever feels noisy,
   swap in Turso's free SQLite-over-HTTP for state persistence.

## Known constraints

- Yahoo data is ~15-min delayed and `yfinance` is unofficial — fine for daily/EOD,
  not intraday.
- The Darvas EMA pair (20/50) is a scaled-down stand-in for the sheet's 50/200,
  chosen because 3–4 month-old listings have fewer than 100 sessions of history;
  revisit when the age window widens.
- GitHub cron can lag 10–30 min — immaterial for post-close swing setups.
