# Sentinel

[![CI](https://github.com/hsutaiyu/sentinel/actions/workflows/ci.yml/badge.svg)](https://github.com/hsutaiyu/sentinel/actions/workflows/ci.yml)
[![Daily Scan](https://github.com/hsutaiyu/sentinel/actions/workflows/sentinel.yml/badge.svg)](https://github.com/hsutaiyu/sentinel/actions/workflows/sentinel.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Sentinel is a daily market watcher and virtual paper-trading lab for recent main-board IPOs on India’s National Stock Exchange (NSE). Every trading day after market close, GitHub Actions builds the recent-listing watchlist, runs three mechanical breakout strategies head-to-head against a bounded DeepSeek agent on identical virtual capital, posts plain-English Telegram alerts, and commits the updated YAML ledger back to git.

> **Educational paper-trading lab only.** Sentinel never connects to a broker, never places or modifies orders, and offers no investment advice. Every entry, stop level, and profit-and-loss figure in this repository is simulated for engineering and research experimentation.

![Sentinel Telegram alerts and weekly Mechanical vs. DeepSeek scorecard](docs/assets/sentinel-preview.png)

## Why I built it this way

Most retail market scanners fail from operational friction: a server to keep patched, a database to host, or broker OAuth sessions that expire every morning and demand manual two-factor login. Because swing breakout setups only need end-of-day candles, Sentinel strips the infrastructure down to a single scheduled workflow.

- **Zero servers and zero databases:** A GitHub Actions cron runs Monday through Friday at `10:45 UTC` (`16:15 IST`), executes the scan, and commits `state/*.yaml` back to the repository. Git gives you versioned, inspectable state for free.
- **One fair benchmark for both systems:** The deterministic rules (`state/positions.yaml`) and the optional DeepSeek agent (`state/ai_positions.yaml`) start with identical ₹1,00,000 virtual portfolios, allocate ₹10,000 per trade, scan the exact same daily NSE watchlist, and use the same gap-aware stop fills (`min(open, stop)`). If a stock opens below its stop price, the ledger records the worse opening gap rather than an optimistic stop price.
- **Bounded agent harness with strict fault isolation:** The DeepSeek competitor runs under a 12-round tool cap, a hard 5-minute wall-clock deadline with countdown reminders, typed JSON tool schemas, an SSRF-guarded webpage reader (blocking requests to private, loopback, or cloud-metadata IPs), and a forced `lock_decisions` finalization step. Simply put, the agent gets real research tools and a ticking clock, while a hard firewall keeps any API timeout or bad tool call from breaking the mechanical scan.
- **Readable alerts for a mixed group:** Telegram messages avoid dense trader shorthand, state exact rupee risk and safety lines, link straight to TradingView charts, and post a Friday scorecard comparing Mechanical against DeepSeek side by side.

## Pipeline overview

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

## Real head-to-head divergence on live data

Because this repository runs live daily scans on `main`, `state/positions.yaml` and `state/ai_positions.yaml` hold real paper trades from recent NSE sessions. Two trades from December 28 to December 31, 2026 show how mechanical rules and an LLM research agent split on the same price action:

- **Same breakout, different exit (`NSE:SYMBIOTEC`, December 28–29):** Both `ipo_base` and DeepSeek bought at ₹1,817.90 on a 3.6× volume breakout. Mechanical rules exited the following day at ₹1,767.60 because price closed back inside the base, while DeepSeek held with a ₹1,680 stop after pulling Q2 earnings (+43% revenue, +169% profit) and a new European contract-manufacturing deal.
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

## The three mechanical setups

All three strategies scan recent **main-board** NSE equities (`EQ` normal rolling settlement and `BE` trade-to-trade delivery series) aged 2 to 120 days; SME Emerge listings are excluded. Thresholds live in `rules/*.yaml` so you can adjust parameters without touching Python code:

1. **Fresh IPO Mini-Box** (`rules/fresh_ipo_box.yaml`, 2–28 days old): Targets early post-listing breakouts clearing a tight mini-box. High-conviction moves (≥ 1.5× box volume) open a paper trade trailing the 10-day exponential moving average (EMA); lighter-volume moves trigger a **Watch** alert marking first support and wait for a pullback followed by a higher-volume second breakout.
2. **IPO Base Breakout** (`rules/ipo_base_breakout.yaml`, 2–120 days old): Triggers when a stock breaks its post-listing high on 2× or higher volume after a tight 20-session base with drying-up volume. It trails the 20-day EMA and exits if price closes back inside the base.
3. **Darvas Box Breakout** (`rules/darvas_box.yaml`, 2–120 days old): Tracks stocks near their post-listing high trading above the 20- and 50-day EMAs whose box ceiling and floor each hold for 3 sessions before closing above the top on 1.5× or higher volume. Whenever a higher box forms, the stop ratchets up to the new box floor.

## DeepSeek AI Trader

Setting `SENTINEL_DEEPSEEK_API_KEY` enables the optional AI competitor (`sentinel/ai_trader.py`), which defaults to `deepseek-flash`:

- **Research tools (`sentinel/ai_tools.py`):** `get_stock_candles` (daily bars from the already-downloaded session cache), `get_stock_fundamentals` (sector, market cap, valuation, business profile), `web_search` (Google News RSS and DuckDuckGo), `fetch_webpage` (SSRF-guarded public HTML extractor), and `lock_decisions`.
- **Execution guardrails:** Automatic hard-stop checks run before the LLM sees its portfolio, buys cap at 2 per day, tool loops cap at 12 rounds or 300 seconds, and every proposed symbol, stop price, and cash allocation passes strict validation before touching `state/ai_positions.yaml`.
- **Skip locally:** Pass `--no-ai` to run only the deterministic setups.

## Local quickstart without credentials

You can run the unit tests and inspect the live tracked scorecard offline with no API keys or Telegram bot:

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
```

To execute a full local dry run that prints every generated alert to stdout without sending Telegram messages:

```bash
python -m sentinel --no-send --no-ai
```

> **NSE geo-fencing caveat:** `archives.nseindia.com` returns HTTP `403` to some residential and VPN IPs outside India and the US. GitHub Actions US runners download the NSE equity master reliably, while `pytest` and `--scorecard --no-send` work completely offline anywhere.

## Fork and deploy your own

Fork the repository, add your Telegram secrets (plus an optional DeepSeek API key), reset `state/*.yaml` if you want a clean ₹1,00,000 ledger, and enable GitHub Actions. See [DEPLOY.md](DEPLOY.md) for the exact steps.

## Codebase map

```text
sentinel/
├── .github/workflows/
│   ├── ci.yml                # ruff + pytest on push and pull requests
│   └── sentinel.yml          # Daily 16:15 IST runner (fork-safe fallback to --no-send)
├── docs/assets/              # Visual preview for this README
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

## Limitations and roadmap

- **Unofficial end-of-day feed:** While `yfinance` is unofficial and delayed by roughly 15 minutes, daily breakout rules act only after market close; this trade-off eliminates the interactive daily 2FA login that breaks unattended broker integrations like Zerodha Kite.
- **Shortened Darvas moving averages:** Classic Darvas setups often filter with 50- and 200-day EMAs, whereas stocks listed within the past 120 days lack 200 sessions of history, so Sentinel scales the trend filter to 20- and 50-day EMAs.
- **Planned work:** A historical backtest replay harness for sweeping YAML thresholds (`volume_mult`, `buffer_pct`, `trail_ema`), pluggable local candle adapters, and an optional SQLite/Turso backend for longer multi-year ledgers.

## License

[MIT](LICENSE)
