# Sentinel

[![CI](https://github.com/hsutaiyu/sentinel/actions/workflows/ci.yml/badge.svg)](https://github.com/hsutaiyu/sentinel/actions/workflows/ci.yml)
[![Daily Scan](https://github.com/hsutaiyu/sentinel/actions/workflows/sentinel.yml/badge.svg)](https://github.com/hsutaiyu/sentinel/actions/workflows/sentinel.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Sentinel is a zero-server daily NSE recent-IPO breakout watcher and virtual paper-trading lab. Every trading day after market close, GitHub Actions fetches recent main-board listings, runs three deterministic breakout setups head-to-head against a bounded DeepSeek tool-calling agent on identical virtual capital, sends plain-English Telegram alerts, and commits the updated YAML ledger back to git.

> **Educational Paper-Trading Lab Only (Not Financial Advice).** Sentinel never connects to a broker, never places or modifies orders, and makes no investment recommendations. All entries, stops, and P&L figures are simulated paper trades for research and engineering experimentation.

![Sentinel Telegram alerts and weekly Mechanical vs. DeepSeek scorecard](docs/assets/sentinel-preview.png)

## Why This Architecture Exists

Most retail market scanners break down from operational drag: a VPS to patch, a database to host, or broker OAuth tokens that expire every morning. Sentinel takes the opposite approach.

- **Zero servers, zero database:** A single GitHub Actions cron (`10:45 UTC / 16:15 IST`, Mon–Fri) runs the EOD batch job and commits `state/*.yaml` atomically back to the repository. Git acts as an auditable, versioned persistence layer.
- **Fair head-to-head benchmark:** The deterministic setups (`state/positions.yaml`) and the optional DeepSeek agent (`state/ai_positions.yaml`) start with identical ₹1,00,000 virtual portfolios, allocate ₹10,000 per trade, share the exact same daily NSE watchlist, and obey the same realistic gap-aware stop execution (`min(open, stop)`).
- **Strict AI harness boundaries:** The DeepSeek agent runs under a 12-round tool cap, a hard 5-minute wall-clock budget with live countdown injection, typed JSON tool schemas, an SSRF-guarded webpage fetcher (blocking private/loopback/link-local IPs), and a forced `lock_decisions` finalization step. Any API timeout or failure is caught cleanly so the deterministic scan is never interrupted.
- **Plain-English group UX:** Alerts skip trader jargon, show exact rupee risk and stop levels, include one-tap TradingView chart links, and summarize the Mechanical vs. AI race every Friday.

## Pipeline Overview

```text
[GitHub Actions cron, 16:15 IST Mon–Fri]
   ├── universe.py    NSE EQUITY_L.csv main-board listings (EQ + BE, 2–120d old)
   ├── candles.py     Chunked yfinance daily OHLCV download with partial retries
   ├── strategies.py  Fresh IPO Mini-Box · IPO Base Breakout · Darvas Box
   ├── watches.py     Low-volume breakout watch list + 2nd-leg retest tracker
   ├── positions.py   Trailing stops, gap-aware fills, atomic YAML persistence
   ├── ai_trader.py   Optional DeepSeek agent (isolated ₹1L ledger, 5-min budget)
   ├── alerts.py      Plain-English Telegram HTML alerts + Friday scorecard
   └── git commit     state/*.yaml persisted back to origin/main
```

## Live Proof: Real Head-to-Head Divergence

This repository runs live daily scans on `main`, so `state/positions.yaml` and `state/ai_positions.yaml` contain real historical paper trades. Two examples from the Dec 28–31, 2026 sessions illustrate how deterministic rules and an LLM research agent behave differently on the same tape:

- **Shared entry, divergent exit (`NSE:SYMBIOTEC`, Dec 28–29):** Both `ipo_base` and DeepSeek bought at ₹1,817.90 on a 3.6× volume breakout. Mechanical rules exited the next day at ₹1,767.60 (`closed back inside base`), while DeepSeek held with a ₹1,680 stop based on Q2 revenue (+43%), profit (+169%), and a European CDMO deal.
- **Autonomous risk management (`NSE:MKJEWELS`, Dec 29–30):** DeepSeek bought at ₹201.48, then proactively exited the next session at ₹196.90 (-2.3%) before hitting its ₹185 stop after flagging a no-news volume spike that closed near the session low as distribution/pump risk.

<details>
<summary>Inspect raw Friday Weekly Scorecard output (<code>python -m sentinel --scorecard --no-send</code>)</summary>

```text
🏆 Weekly Paper Scorecard · Fri 01 Jan
Mechanical: ₹98,926.44 (-1.1% on ₹100,000)
Realized: -₹1,041.95 (9 closed · 33% win rate)
Open: -₹31.61 (3 active)

⚔️ Mechanical vs. DeepSeek AI:
• Mechanical: ₹98,926.44 (-1.1%) · 9 closed · 3 open
• 🤖 DeepSeek: ₹98,879.58 (-1.1%) · 2 closed (0% wins) · 4 open

By setup:
• IPO Base: -₹220.07 (2 closed (50% wins))
• Darvas Box: -₹853.49 (7 closed (29% wins) · 3 open)

Open paper trades:
• THELEELA (Darvas Box): ₹779.50 (+6.9% · stop ₹740.10)
• ATHERENERG (Darvas Box): ₹2,097.70 (+3.2% · stop ₹2,002.80)
• DOLLEX (Darvas Box): ₹44.79 (-9.5% · stop ₹41.88)

Best: FLUOROCHEM (+1.0%) · Worst: GFLLIMITED (-2.8%)
```

</details>

## The Three Deterministic Setups

All strategies scan recent **main-board** NSE listings (`EQ` and `BE` delivery series, 2–120 days old; SME Emerge names are excluded). Parameters live in `rules/*.yaml` so setups can be tuned without code changes:

1. **Fresh IPO Mini-Box** (`rules/fresh_ipo_box.yaml`, 2–28 days old): Detects early post-listing breakouts clearing a tight mini-box. High-conviction breaks (≥ 1.5× box volume) open a paper trade trailing the 10-day EMA; lighter-volume breaks register a **Watch** alert naming first support and track for a pullback plus 2nd-leg breakout on volume.
2. **IPO Base Breakout** (`rules/ipo_base_breakout.yaml`, 2–120 days old): Detects post-listing high breakouts on 2×+ volume following a tight 20-session base with drying-up volume. Trails the 20-day EMA and exits if the close falls back inside the base.
3. **Darvas Box Breakout** (`rules/darvas_box.yaml`, 2–120 days old): Tracks stocks near their post-listing high above the 20/50 EMAs (adapted from 50/200 for younger listings) whose box ceiling and floor each hold 3 sessions before closing above the top on 1.5×+ volume. Raises the stop to each newly formed higher box floor.

## DeepSeek AI Trader (Optional)

Setting `SENTINEL_DEEPSEEK_API_KEY` enables the autonomous AI competitor (`sentinel/ai_trader.py`) using `deepseek-flash` by default:

- **Tools available (`sentinel/ai_tools.py`):** `get_stock_candles`, `get_stock_fundamentals`, `web_search` (Google News RSS + DuckDuckGo), `fetch_webpage` (SSRF-guarded public HTML reader), and `lock_decisions`.
- **Hard guardrails:** Max 2 new buys per day, max 12 tool rounds, 300-second wall-clock cap, automatic hard-stop enforcement before the LLM runs, and strict validation of symbols, stops, and cash sizing before any virtual trade is written.
- **Pass `--no-ai`** locally to run only the deterministic setups.

## 60-Second Local Quickstart (No Credentials Required)

You can inspect the live tracked paper ledger and run the full unit test suite with zero API keys or Telegram setup:

```bash
git clone https://github.com/hsutaiyu/sentinel.git
cd sentinel
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# 1. Run all unit tests and linting
pytest -q && ruff check sentinel tests

# 2. Preview the live Mechanical vs. DeepSeek scorecard offline
python -m sentinel --scorecard --no-send

# 3. Check config, rules, state, and upstream data sources
python -m sentinel --doctor
```

To run a full local dry run (computes everything, prints rendered alerts to stdout, sends nothing to Telegram):

```bash
python -m sentinel --no-send --no-ai
```

> **Note on NSE network access:** `archives.nseindia.com` geo-fences or rate-limits some non-India/non-US residential and VPN IPs with HTTP `403`. GitHub Actions US runners fetch the NSE equity master reliably, and `--scorecard --no-send` plus `pytest` always run 100% offline.

## Fork & Run Your Own in 5 Minutes

Fork the repo, add two Telegram Actions secrets (plus an optional DeepSeek key), reset `state/*.yaml` to empty ledgers, and enable Actions. See [DEPLOY.md](DEPLOY.md) for the exact step-by-step walkthrough.

## Codebase Layout

```text
sentinel/
├── .github/workflows/
│   ├── ci.yml                # ruff + pytest on push and PRs
│   └── sentinel.yml          # Daily 16:15 IST EOD runner (fork-safe)
├── docs/assets/              # README visual previews
├── rules/                    # YAML strategy parameter files
│   ├── fresh_ipo_box.yaml
│   ├── ipo_base_breakout.yaml
│   └── darvas_box.yaml
├── sentinel/
│   ├── main.py               # EOD orchestrator (--no-send, --no-ai, --scorecard, --doctor, --force)
│   ├── config.py             # Pydantic env settings (SENTINEL_*)
│   ├── universe.py           # NSE EQUITY_L.csv recent-IPO builder (EQ + BE) + overrides
│   ├── candles.py            # Chunked yfinance daily OHLCV downloader with retries
│   ├── strategies.py         # Fresh IPO Mini-Box, IPO Base, and Darvas Box detectors
│   ├── watches.py            # Low-volume breakout watch list & 2nd-leg retest tracker
│   ├── positions.py          # Trailing stops, gap-aware exits, atomic YAML state
│   ├── paper.py              # Virtual ₹1L portfolio sizing, P&L, and scorecard math
│   ├── ai_tools.py           # Candles, fundamentals, news/web search, SSRF-safe reader
│   ├── ai_trader.py          # Bounded 12-round / 5-min DeepSeek competitor
│   ├── alerts.py             # Plain-English Telegram HTML alerts, digests, scorecards
│   ├── symbols.py            # NSE:SYMBOL -> Yahoo Finance ticker mapping
│   └── notify/               # Notifier interface + Telegram sender & chat-id helper
├── state/                    # Git-backed runtime state
│   ├── positions.yaml        # Mechanical virtual ledger + last_candle_date
│   ├── ai_positions.yaml     # DeepSeek AI virtual ledger
│   └── universe.yaml         # Optional manual symbol adds/excludes
└── tests/                    # pytest suite (strategies, paper math, AI harness, SSRF, CLI)
```

## Limitations & Roadmap

- **EOD data only:** Yahoo Finance (`yfinance`) is unofficial and delayed; it works well for post-close daily swing setups, not intraday execution.
- **Why no Zerodha Kite integration in CI:** Interactive daily 2FA login (`kite auth login`) conflicts with unattended GitHub Actions cron runs; Sentinel prioritizes zero-maintenance daily reliability.
- **Darvas EMA scaling:** Uses 20/50 EMAs instead of 50/200 because listings under 4 months old do not have 200 sessions of price history.
- **Planned improvements:** Historical backtest replay harness for parameter sweeps (`volume_mult`, `buffer_pct`, `trail_ema`), pluggable local candle providers, and optional SQLite/Turso storage for long-running ledgers.

## License

[MIT](LICENSE)
