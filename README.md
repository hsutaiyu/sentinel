# Sentinel

A private market-watching service on top of the Zerodha Kite Connect API.
It streams live market data, evaluates rules written in a small YAML DSL, and
pushes alerts to a Telegram group. A lightweight installable PWA dashboard lets
you and your friends manage shared watchlists and view logs.

> **v1 is a watcher only — it never places or modifies orders.**

## Architecture

```
Kite Connect (1 API key)
      │  daily login + WebSocket ticks
      ▼
 Sentinel service (Python) ──► Rule engine (YAML DSL) ──► Telegram alerts
      │                                                    ▲
      ▼                                                    │
 PWA dashboard (FastAPI)  ── watchlists · logs · Kite login ┘
      │
   SQLite
```

See the architecture notes and phased plan in `PLAN.md` (kept local, not committed).

## Market data providers

Sentinel is provider-agnostic — the rule engine consumes a normalized tick
regardless of source. Pick one via `SENTINEL_PROVIDER`:

- **`yahoo`** (default) — free, no keys, ~15-min delayed, polled every 60s. Good
  for swing/EOD alerts. Uses the unofficial `yfinance` library.
- **`kite`** — paid (₹500/mo), real-time WebSocket ticks. Needs Kite API keys and
  a daily login via the dashboard.

Start free on Yahoo; switch to Kite later by flipping one env var — no rule changes.

## Requirements

- Python 3.12+
- A Telegram bot token (via [@BotFather](https://t.me/BotFather)) and target chat id.
- **Only for `provider=kite`:** a Zerodha Kite Connect app (API key + secret) with the data plan.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env   # then fill in your keys
```

## Run

```bash
# Web dashboard + PWA
uvicorn sentinel.web.app:app --host 0.0.0.0 --port 8000

# Or the full service entrypoint (dashboard + streaming + rule engine)
python -m sentinel.main
```

Open `http://<host>:8000` on your phone and use **Add to Home Screen** to install the PWA.

## Kite's daily login

Kite access tokens expire every trading day. Each morning, open the dashboard and
hit **Login to Kite** to mint a fresh token before market open.

## Layout

```
sentinel/
  config.py          # settings (env-driven)
  main.py            # service entrypoint (scheduler + streaming + web)
  kite/              # session/auth, instrument master, WebSocket streaming
  rules/             # YAML DSL models, loader, evaluation engine
  notify/            # notifier interface + Telegram
  storage/           # SQLite models + db access
  web/               # FastAPI app, PWA (manifest, service worker), dashboard
rules/               # your YAML rule files (see rules/nifty_breakout.yaml)
```
