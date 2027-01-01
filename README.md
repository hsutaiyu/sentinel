<div align="center">
  <img alt="Sentinel" src="docs/assets/header.svg" width="242" height="76">

  <p>
    <a href="https://github.com/hsutaiyu/sentinel/actions/workflows/ci.yml"><img src="https://github.com/hsutaiyu/sentinel/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
    <a href="https://github.com/hsutaiyu/sentinel/actions/workflows/sentinel.yml"><img src="https://github.com/hsutaiyu/sentinel/actions/workflows/sentinel.yml/badge.svg" alt="Daily Scan"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT"></a>
  </p>

  <p>
    <a href="#quick-start">Quick Start</a> ·
    <a href="AGENTS.md">Agent Brief</a> ·
    <a href="#customizing-sentinel">Strategies</a> ·
    <a href="#deepseek-ai-trader">DeepSeek Trader</a> ·
    <a href="DEPLOY.md">Deploy Guide</a>
  </p>
</div>

---

Sentinel is a zero-server market watcher and paper-trading lab for recent main-board IPOs on India’s National Stock Exchange (NSE). Every weekday after market close, GitHub Actions scans recent listings, runs three mechanical breakout rules head-to-head against a bounded DeepSeek agent on identical virtual capital, posts plain-English Telegram alerts, and commits the updated YAML ledger back to git.

> **Educational paper-trading lab only.** Sentinel never connects to a broker, never places or modifies orders, and offers no investment advice. Every entry, stop level, and profit-and-loss figure in this repository is simulated for engineering and research experimentation.

![Sentinel Telegram alerts and weekly Mechanical vs. DeepSeek scorecard](docs/assets/sentinel-preview.png)

## Under the hood

- **GitHub Actions cron and git YAML ledger:** Runs Monday through Friday at `10:45 UTC` (`16:15 IST`) with zero servers and zero databases; every position, watch item, and holiday guard lives in `state/*.yaml`.
- **End-of-day NSE data pipeline:** Fetches `EQUITY_L.csv` main-board listings (`EQ` + `BE` series, aged 2 to 120 days; SME Emerge excluded) and downloads daily OHLCV bars via `yfinance` in chunked retries.
- **Declarative YAML strategy rules (`rules/*.yaml`):** Breakout parameters live in YAML so thresholds change without touching Python.
- **Bounded DeepSeek harness (`sentinel/ai_trader.py`):** Runs under a 12-round tool cap, a hard 5-minute wall-clock deadline, typed JSON schemas, an SSRF-guarded webpage reader, and a forced `lock_decisions` finalization step completely isolated from the mechanical scan.

## Features

| Feature | Why it helps |
| --- | --- |
| **Fair head-to-head benchmark** | Mechanical rules (`state/positions.yaml`) and the optional DeepSeek agent (`state/ai_positions.yaml`) start on identical ₹1,00,000 virtual portfolios, allocate ₹10,000 per trade, scan the exact same watchlist, and share gap-aware stop fills (`min(open, stop)`). |
| **Three mechanical breakout setups** | Scans Fresh IPO Mini-Box, IPO Base Breakout, and Darvas Box rules on recent NSE listings, plus a Watch list for lighter-volume breakouts awaiting a pullback and 2nd-leg retest. |
| **Research-backed AI competitor** | Gives DeepSeek cached daily bars, stock fundamentals, Google News / DuckDuckGo search, and an SSRF-safe webpage reader while isolating any API failure from the deterministic scan. |
| **Plain-English Telegram alerts** | Replaces dense trader shorthand with clear rupee risk, safety lines, TradingView links, evening digests, and a Friday Mechanical vs. DeepSeek scorecard. |
| **Fork-safe zero-secret fallback** | Falls back automatically to paper-only mode (`--no-send`) on forks when Telegram or DeepSeek secrets are absent, updating `state/*.yaml` without failing Actions. |

### Mechanical vs. DeepSeek AI

| Dimension | Mechanical rules (`positions.yaml`) | DeepSeek AI Trader (`ai_positions.yaml`) |
| --- | --- | --- |
| **Virtual capital & sizing** | ₹1,00,000 start · ₹10,000 per trade | ₹1,00,000 start · ₹10,000 per trade (max 2 buys/day) |
| **Decision basis** | Pure OHLCV breakout rules in `rules/*.yaml` | Candles + fundamentals + live news/web research |
| **Stops and exits** | Trailing EMA / Darvas floor + gap-aware `min(open, stop)` | Hard-stop pre-check before LLM runs + voluntary thesis/risk exits |
| **Fault isolation** | Always runs first and independently | Optional (`SENTINEL_DEEPSEEK_API_KEY`); errors never block mechanical scan |

## Real head-to-head divergence on live data

Because this repository runs live daily scans on `main`, `state/positions.yaml` and `state/ai_positions.yaml` hold real paper trades from recent NSE sessions. Two trades from December 28 to December 31, 2026 show how mechanical rules and an LLM research agent split on the same price action:

- **Same breakout, different exit (`NSE:SYMBIOTEC`, December 28–29):** Both `ipo_base` and DeepSeek bought at ₹1,817.90 on a 3.6× volume breakout. Mechanical rules exited the next day at ₹1,767.60 because price closed back inside the base, while DeepSeek held with a ₹1,680 stop after pulling Q2 earnings (+43% revenue, +169% profit) and a new European contract-manufacturing deal.
- **Proactive pump-risk exit (`NSE:MKJEWELS`, December 29–30):** DeepSeek entered at ₹201.48, then exited voluntarily the next session at ₹196.90 (-2.3%) before hitting its ₹185 stop because the stock spiked roughly 30% on 70× volume with no news and closed near the session low.

<details>
<summary>Inspect the raw Friday Weekly Scorecard output from January 1</summary>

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

## Quick start

You do not need to set up Python environments, edit YAML ledgers, or hunt for Telegram chat IDs manually. Paste this into **Claude Code**, **Codex**, **Antigravity**, **Hermes**, **Cursor**, or your preferred agent harness:

```text
Clone https://github.com/hsutaiyu/sentinel and follow AGENTS.md to set up Sentinel for me.
```

Your agent reads [AGENTS.md](AGENTS.md) and walks through the setup with you:

1. Sets up the local environment, runs linting and unit tests, and prints the live Mechanical vs. DeepSeek scorecard offline from `state/` (zero API keys needed).
2. If you want your own daily scanner, forks the repo, resets `state/*.yaml` to a fresh ₹1,00,000 ledger, discovers your Telegram group chat ID, configures repository secrets, and runs a `dry_run: true` GitHub Actions smoke test.

<details>
<summary>Run offline scorecard and tests manually without an agent</summary>

```bash
git clone https://github.com/hsutaiyu/sentinel.git
cd sentinel
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# 1. Run linting and unit tests
ruff check sentinel tests && pytest -q

# 2. Print the Mechanical vs. DeepSeek scorecard offline from state/
python -m sentinel --scorecard --no-send

# 3. Inspect rules, state files, credentials, and upstream reachability
python -m sentinel --doctor

# 4. Run a full dry scan to stdout without Telegram or DeepSeek
python -m sentinel --no-send --no-ai
```

> **NSE geo-fencing caveat:** `archives.nseindia.com` returns HTTP `403` to some residential and VPN IPs outside India and the US. GitHub Actions US runners download the NSE equity master reliably, while `pytest` and `--scorecard --no-send` work completely offline anywhere.

</details>

## Why I built it this way

Most personal market scanners fail from operational friction: a server to keep patched, a database to host, or broker OAuth sessions that expire every morning and demand interactive two-factor login. I originally started Sentinel in August 2026 as a Zerodha Kite watcher with a PWA dashboard, then stripped out the broker login, server, and database once I realized swing breakout rules only need end-of-day candles.

GitHub Actions plus git-backed YAML gives you a versioned, auditable ledger for free. Running a bounded DeepSeek research agent beside three deterministic setups on identical virtual capital turns that daily cron into a live experiment: do earnings, news, and pump-risk checks actually beat simple breakout rules over time? I keep the weekday cron live on `main` so anyone can inspect real paper trades and weekly scorecards straight from git history.

## Customizing Sentinel

Tell your agent whenever you want to adjust breakout thresholds in `rules/*.yaml`, add or exclude tickers in `state/universe.yaml`, drop a paper trade, or enable the DeepSeek competitor.

### The three mechanical setups

| Setup | Rule file | Age window | Entry and exit logic |
| --- | --- | --- | --- |
| **Fresh IPO Mini-Box** | `rules/fresh_ipo_box.yaml` | 2–28 days | Early breakout above a tight mini-box; ≥ 1.5× volume opens a trade trailing the 10-day EMA, while lighter volume triggers a **Watch** for a pullback and 2nd-leg breakout. |
| **IPO Base Breakout** | `rules/ipo_base_breakout.yaml` | 2–120 days | Breaks post-listing high on ≥ 2× volume after a tight 20-session base with drying volume; trails the 20-day EMA and exits on a close back inside the base. |
| **Darvas Box Breakout** | `rules/darvas_box.yaml` | 2–120 days | Near post-listing high above 20- and 50-day EMAs; ceiling and floor hold 3 sessions before closing above the top on ≥ 1.5× volume, ratcheting stops to each higher box floor. |

### DeepSeek AI Trader

Adding `SENTINEL_DEEPSEEK_API_KEY` enables `sentinel/ai_trader.py` (defaulting to `deepseek-flash`):

- **Research tools (`sentinel/ai_tools.py`):** `get_stock_candles` (session cache), `get_stock_fundamentals` (sector, valuation, profile), `web_search` (Google News RSS and DuckDuckGo), `fetch_webpage` (SSRF-guarded public HTML reader), and `lock_decisions`.
- **Execution guardrails:** Automatic hard-stop checks run before the LLM sees its portfolio, buys cap at 2 per day, tool loops cap at 12 rounds or 300 seconds, and every symbol, stop price, and cash allocation passes validation before writing `state/ai_positions.yaml`.

## Limitations and roadmap

- **Unofficial end-of-day feed:** While `yfinance` is unofficial and delayed by roughly 15 minutes, daily breakout rules act only after market close; this trade-off avoids the interactive daily 2FA login that breaks unattended broker integrations like Zerodha Kite.
- **Shortened Darvas moving averages:** Classic Darvas setups often use 50- and 200-day EMAs, whereas stocks listed within the past 120 days lack 200 sessions of history, so Sentinel scales the trend filter to 20- and 50-day EMAs.
- **Planned work:** A historical backtest replay harness for sweeping YAML thresholds (`volume_mult`, `buffer_pct`, `trail_ema`), pluggable local candle adapters, and an optional SQLite/Turso backend for longer multi-year ledgers.

## Guides and reference

| Guide | What’s inside |
| --- | --- |
| [AGENTS.md](AGENTS.md) | End-to-end setup, local verification, and fork-deployment brief read by your agent |
| [DEPLOY.md](DEPLOY.md) | Manual GitHub Actions deployment, secrets table, operating rules, and troubleshooting |

<details>
<summary>Pipeline overview</summary>

```text
GitHub Actions cron (16:15 IST, Mon-Fri)
  ├── universe.py    Fetch NSE EQUITY_L.csv main-board listings (EQ + BE series, 2-120 days old)
  ├── candles.py     Download daily OHLCV bars via yfinance in chunks with partial retries
  ├── strategies.py  Scan Fresh IPO Mini-Box, IPO Base Breakout, and Darvas Box rules
  ├── watches.py     Track low-volume fresh-IPO breakouts for pullback and 2nd-leg confirmation
  ├── positions.py   Update trailing stops, compute gap-aware exits, write atomic YAML
  ├── ai_trader.py   Run optional DeepSeek competitor on an isolated ₹1,00,000 virtual ledger
  ├── alerts.py      Draft plain-English Telegram HTML alerts, evening digest, Friday scorecard
  └── git commit     Persist state/*.yaml back to origin/main
```

</details>

<details>
<summary>Codebase map</summary>

```text
sentinel/
├── AGENTS.md                 # End-to-end setup and operating brief for your agent
├── .github/workflows/
│   ├── ci.yml                # ruff + pytest on push and pull requests
│   └── sentinel.yml          # Daily 16:15 IST runner (fork-safe fallback to --no-send)
├── docs/assets/              # Header tile and visual preview for this README
├── rules/                    # Declarative YAML parameters per strategy
│   ├── fresh_ipo_box.yaml
│   ├── ipo_base_breakout.yaml
│   └── darvas_box.yaml
├── sentinel/
│   ├── main.py               # CLI and EOD orchestrator
│   ├── config.py             # Pydantic env settings (SENTINEL_*)
│   ├── universe.py           # NSE EQUITY_L.csv builder (EQ + BE) and manual overrides
│   ├── candles.py            # Chunked yfinance daily OHLCV fetcher with retries
│   ├── strategies.py         # Fresh IPO Mini-Box, IPO Base, and Darvas Box detectors
│   ├── watches.py            # Low-volume breakout watch list and 2nd-leg retest tracker
│   ├── positions.py          # Trailing stops, gap-aware exits, atomic YAML persistence
│   ├── paper.py              # Virtual ₹1,00,000 sizing, P&L math, scorecard aggregation
│   ├── ai_tools.py           # Candles, fundamentals, news/web search, SSRF-safe reader
│   ├── ai_trader.py          # Bounded 12-round / 5-minute DeepSeek trading agent
│   ├── alerts.py             # Plain-English Telegram HTML alerts, digests, scorecards
│   ├── symbols.py            # NSE symbol to Yahoo Finance ticker mapping
│   └── notify/               # Notifier interface, Telegram sender, chat-id discovery CLI
├── state/                    # Git-backed runtime state
│   ├── positions.yaml        # Mechanical ledger and last_candle_date holiday guard
│   ├── ai_positions.yaml     # DeepSeek AI ledger
│   └── universe.yaml         # Optional manual symbol additions or exclusions
└── tests/                    # pytest suite covering strategies, paper math, AI harness, SSRF
```

</details>

## License

[MIT](LICENSE)
