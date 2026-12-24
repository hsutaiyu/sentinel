# Sentinel

A private, **daily** market-watching service for NSE setups. It runs once a day
after market close, checks two mechanical setups against the day's candles, and
pushes friendly alerts to a shared Telegram group. No servers, no dashboard, no
order placement — just a watcher that follows the playbook.

> **Sentinel never places or modifies orders.** It only tells you what the
> setups say.

## How it works

```
[GitHub Actions, ~16:15 IST Mon-Fri]
   → universe (recent main-board listings, up to 4 months / 4–120d old)
   → yfinance: 1y daily candles (fresh each run)
   → entry detectors (Fresh IPO mini-box · IPO base · Darvas box) + retest watches
   → position tracker + paper lab + optional DeepSeek AI trader
   → Telegram (plain-English alerts, chart links, evening digest, Friday scorecard)
   → state/ committed back to git
```

## The three setups

All setups scan recent **main-board** NSE listings **up to 3–4 months old
(4–120 days)** from the NSE equity master. SME Emerge names are excluded.

- **Fresh IPO Mini-Box** (`rules/fresh_ipo_box.yaml`, 4–45 days old) — catches
  early post-listing breakouts (even 4–15 day old IPOs) clearing a tight mini-box.
  - **High conviction** (≥ 1.5× box volume): opens a paper trade immediately
    and trails along the 10-day EMA.
  - **Lower probability** (< 1.5× box volume): posts a **Watch** alert naming
    the 1st support level and tracks it for a pullback + 2nd breakout on volume.
- **IPO Base Breakout** (`rules/ipo_base_breakout.yaml`, up to 120 days old) —
  breaking their post-listing high on 2×+ volume after a tight 20-session base
  with drying-up volume. Trails along the 20-day EMA; exits if the close falls
  back inside the base.
- **Darvas Box Breakout** (`rules/darvas_box.yaml`, up to 120 days old) — near
  the post-listing high and above the 20/50 EMAs; a box top/bottom that each
  hold 3 sessions, then a close above the top on 1.5×+ volume. When a new
  higher box forms, moves the stop to its floor.

Parameters live in `rules/*.yaml` and default to the setup sheets' values (the
Darvas EMA pair is scaled down from the sheet's 50/200 to 20/50 because a
3–4 month-old listing has fewer than 100 sessions of history).

## Paper trading lab

When a setup fires, Sentinel opens a **virtual paper trade** (default ₹10,000
allocation out of a ₹1,00,000 virtual portfolio), explains why the stock broke
out in plain English with its exact rupee risk and a 1-tap TradingView chart
link, and tracks its trailing stop and exit P&L in `state/positions.yaml`.

- Each evening digest includes the live paper P&L.
- Every **Friday**, Sentinel posts a **Weekly Paper Scorecard** comparing IPO
  Base vs. Darvas Box win rates, P&L, open trades, and best/worst closed trades.
- Run `python -m sentinel --scorecard --no-send` anytime to inspect the current
  scorecard locally. Delete a line in `state/positions.yaml` to drop a trade.

## DeepSeek AI Trader (optional head-to-head experiment)

Set `SENTINEL_DEEPSEEK_API_KEY` (locally in `.env` or as a GitHub Actions
secret) to enable an autonomous **DeepSeek AI Trader** that competes head-to-head
against the deterministic setups on an identical ₹1,00,000 virtual portfolio
(`state/ai_positions.yaml`):

- Runs alongside the deterministic pipeline without ever altering or blocking it.
- Gets today's full watchlist snapshot + live tools (OHLCV candles, company
  fundamentals, Google News + DuckDuckGo internet search, and webpage reading).
- Strictly capped by a **5-minute wall-clock deadline** (`SENTINEL_AI_TIME_BUDGET_SECONDS=300`),
  forcing a final trade lock before time runs out.
- Hard stop-losses are enforced automatically with the same gap-aware execution
  as the mechanical bot, and every Friday's scorecard compares **Mechanical vs.
  DeepSeek AI** side by side. Pass `--no-ai` to skip it on a local run.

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
python -m sentinel --doctor                      # verify config, rules, and data sources
python -m sentinel --scorecard --no-send         # preview the paper-trading scorecard
python -m sentinel --no-send                     # dry run (no network sends)
```

## Deploy (free)

Push to GitHub, add the two Telegram secrets, and
`.github/workflows/sentinel.yml` runs it every trading day at 16:15 IST for
free. See [DEPLOY.md](DEPLOY.md).

## Layout

```
sentinel/
  config.py            # env-driven settings (SENTINEL_*)
  main.py              # one-shot EOD runner (universe → candles → detectors → positions → alerts)
  candles.py           # yfinance daily OHLCV download
  universe.py          # recent-listing watchlist (90–120d window) + manual overrides
  strategies.py        # entry detectors (ipo_base_breakout, darvas_box)
  positions.py         # auto-track: trailing stops, realistic exit fills, atomic YAML
  watches.py           # low-volume breakout watch list + 2nd-leg retest tracker
  paper.py             # virtual portfolio sizing, P&L, and weekly scorecard math
  ai_tools.py          # live research tools (candles, fundamentals, web search, fetch)
  ai_trader.py         # timed 5-min DeepSeek AI trader competitor + AI ledger
  alerts.py            # plain-English group Telegram alerts + chart links + scorecard
  notify/              # notifier interface + Telegram (send-only)
  symbols.py           # EXCHANGE:TRADINGSYMBOL → Yahoo ticker mapping
state/                 # git-backed runtime state (positions + universe overrides)
rules/                 # strategy YAML configs (setup params)
tests/                 # pytest suite
```
