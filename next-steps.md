# Sentinel — Next Steps

Pick-up guide for continuing the build. Sentinel is a **watcher only** (no order
placement in v1): free Yahoo market data → YAML rules → Telegram alerts, with an
installable PWA dashboard for shared watchlists and logs.

## Current state (what works today)

- **Data provider abstraction** — swap sources via `SENTINEL_PROVIDER`:
  - `yahoo` (default): free, ~15-min delayed, polled every 60s. No keys. Verified live.
  - `kite`: paid, real-time WebSocket. Swappable, needs API keys + daily login.
- **Rule engine + YAML DSL** — `ltp` thresholds/crossings and `pct_change` vs
  prev-close/day-open, with per-rule cooldowns. Examples in `rules/`.
- **Telegram alerts** — wired and tested end-to-end (bot `@sentinel_86_bot` →
  group "Sentinel"). Notifier is pluggable (ntfy/Web Push can be added).
- **PWA dashboard** (FastAPI) — installable, shared watchlist CRUD, alert log
  feed, provider-aware banner, Kite daily-login flow.
- **Storage** — SQLite (watchlist + alert log).
- **Tests** — 7 passing (`.venv/bin/python -m pytest`).

## Run it

```bash
cd "/Users/prashant/Work/sentinel"
source .venv/bin/activate
python -m sentinel.main          # dashboard + polling + rule engine
# or just the dashboard:
uvicorn sentinel.web.app:app --host 0.0.0.0 --port 8000
```

Open `http://<host>:8000` on your phone → **Add to Home Screen** to install.

## IMPORTANT: secrets are local only

`.env` is gitignored, so it is **not** in the repo. On this machine it already
holds the working Telegram bot token + chat id. If you clone this elsewhere,
recreate `.env` from `.env.example` and re-add:

- `SENTINEL_TELEGRAM_BOT_TOKEN`, `SENTINEL_TELEGRAM_CHAT_ID`
- `SENTINEL_DASHBOARD_SECRET` (change from `change-me`)
- Kite keys only if you set `SENTINEL_PROVIDER=kite`

Telegram chat-id helper: `python -m sentinel.notify.telegram_setup {chats|test}`.

## Prioritized next steps

1. **Live watchlist re-subscribe** *(highest value)* — the provider reads the
   watchlist once at startup. Wire dashboard add/remove to
   `provider.update_symbols()` so changes apply without a restart.
   Touch: `sentinel/web/app.py` (watchlist routes), `sentinel/main.py` (hold a
   provider ref + push updates), `providers/yahoo.py` (already has `update_symbols`).

2. **`/test-alert` button in the dashboard** — let any friend fire a test push
   without the CLI. Add a route that calls the notifier + a button in
   `web/templates/index.html`.

3. **Dashboard polish**
   - Replace `window.prompt()` key entry with an inline field (some in-app
     browsers block `prompt()`), in `web/static/app.js` + `index.html`.
   - Add a 180×180 PNG `apple-touch-icon` for a crisp home-screen icon.

4. **Market-hours scheduling** *(Phase 5)* — only poll/stream during NSE hours
   (09:15–15:30 IST) and skip holidays. Add APScheduler in `main.py`.

5. **Richer DSL** *(Phase 6)* — indicators (SMA/RSI/crossovers) need historical
   candles; for `kite` that's the historical API (3 req/s, cache it). Extend
   `rules/models.py` + `rules/engine.py`.

6. **Deploy** — `Dockerfile` + `docker-compose.yml` are ready for a VPS. Set
   `.env` on the box, mount `rules/` and a data volume, run `docker compose up -d`.

## Known constraints

- Yahoo data is ~15-min delayed and `yfinance` is unofficial (can break; poll
  gently). Fine for swing/EOD; not for intraday — switch to `kite` if you need
  real-time.
- Kite access tokens expire daily; the dashboard "Login to Kite" mints a fresh
  one each morning.

## Layout

```
sentinel/
  config.py            # env-driven settings (SENTINEL_*)
  main.py              # service entrypoint: provider -> engine -> notifier + web
  providers/           # base + yahoo (free) + kite_provider + symbol mapping
  kite/                # Kite session/auth, instruments, WebSocket streaming
  rules/               # YAML DSL models, loader, tick engine
  notify/              # notifier interface, telegram, telegram_setup helper
  storage/             # SQLite models + db
  web/                 # FastAPI app + PWA (manifest, service worker, dashboard)
rules/                 # your YAML rule files
tests/                 # pytest suite
```
