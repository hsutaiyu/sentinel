# Sentinel

A private, **daily** market-watching service for NSE setups. It runs once a day
after market close, checks two mechanical setups against the day's candles, and
pushes friendly alerts to a shared Telegram group. No servers, no dashboard, no
order placement — just a watcher that follows the playbook.

> **Sentinel never places or modifies orders.** It only tells you what the
> setups say.

## How it works

```
[GitHub Actions, ~15:45 IST Mon-Fri]
   → universe (recent listings, 90–120d old, from NSE masters)
   → yfinance: 1y daily candles (fresh each run)
   → entry detectors (IPO base breakout · Darvas box breakout, 20/50 EMA)
   → position tracker (trailing stops · exits)   ← auto-track
   → Telegram (rich alerts + evening digest)
   → state/ committed back to git
```

## The two setups

Both setups scan the same watchlist: recent **main-board** listings **3–4 months
old (90–120 days)** from the NSE equity master. SME Emerge names are excluded.

- **IPO Base Breakout** — breaking their post-listing high on 2×+ volume, after
  a tight base with drying-up volume. Trail the stop along the 20-day EMA; exit
  if the close falls back inside the base.
- **Darvas Box Breakout** — near the post-listing high and above the 20/50 EMAs;
  a box top/bottom that each hold 3 sessions, then a close above the top on
  1.5×+ volume. When a new higher box forms, move the stop to its floor.

Parameters live in `rules/*.yaml` and default to the setup sheets' values (the
Darvas EMA pair is scaled down from the sheet's 50/200 to 20/50 because a
3–4 month-old listing has fewer than 100 sessions of history).

## Auto-track

When a setup fires, Sentinel opens a position (assumes you took it) and, each
day, tells the group whether to raise the stop or exit. Positions live in
`state/positions.yaml` — delete a line there to drop a position you skipped.

## Requirements

- A Telegram bot token (via [@BotFather](https://t.me/BotFather)) and your
  group's chat id.
- Python 3.12+ to run locally — or just push to GitHub and let Actions run it.

## Setup (local)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env                       # fill in your Telegram token + chat id
python -m sentinel.notify.telegram_setup chats   # discover your group's chat id
python -m sentinel.notify.telegram_setup test    # send a test message
python -m sentinel --no-send                     # dry run (no network sends)
```

## Deploy (free)

Push to GitHub, add the two Telegram secrets, and
`.github/workflows/sentinel.yml` runs it every trading day at 15:45 IST for
free. See [DEPLOY.md](DEPLOY.md).

## Layout

```
sentinel/
  config.py            # env-driven settings (SENTINEL_*)
  main.py              # one-shot EOD runner (universe → candles → detectors → positions → alerts)
  candles.py           # yfinance daily OHLCV download
  universe.py          # recent-listing watchlist (90–120d window) + manual overrides
  strategies.py        # entry detectors (ipo_base_breakout, darvas_box)
  positions.py         # auto-track: trailing stops + exits
  alerts.py            # friendly group Telegram message drafting
  notify/              # notifier interface + Telegram (send-only)
  symbols.py           # EXCHANGE:TRADINGSYMBOL → Yahoo ticker mapping
state/                 # git-backed runtime state (positions + universe overrides)
rules/                 # strategy YAML configs (setup params)
tests/                 # pytest suite
```
