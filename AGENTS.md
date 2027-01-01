# Agent Setup and Operating Brief

You are setting up, inspecting, or deploying **Sentinel** for the user.

**Core rule:** The user should never have to create virtual environments, run `pytest`, hand-edit YAML state files, or hunt for Telegram chat IDs by themselves. You handle local setup, tests, offline scorecard inspection, rule tuning, and GitHub Actions deployment steps; the user only supplies their Telegram bot token (from `@BotFather`) and optional DeepSeek API key when deploying their own scanner.

> **Educational paper-trading lab only.** Sentinel never connects to a broker or executes real orders. Keep this clear when onboarding new users.

---

## First-time setup sequence

Walk through these four stages in order whenever a user asks you to set up Sentinel.

### Stage 1: Verify the local runtime and show the live scorecard

1. Confirm `python3 --version` is 3.11 or higher.
2. Create a local virtual environment (if `.venv/` does not exist), install Sentinel with dev dependencies, and run checks silently:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -e ".[dev]"
   .venv/bin/ruff check sentinel tests
   .venv/bin/pytest -q
   ```
3. Print the live Mechanical vs. DeepSeek scorecard offline from `state/*.yaml` (zero API keys or network calls needed):
   ```bash
   .venv/bin/python -m sentinel --scorecard --no-send
   ```
4. Summarize the current scorecard and open positions for the user so they see real tracked data immediately.

### Stage 2: Ask what the user wants to do next

Ask one clear question:
- Do they just want to explore, back-inspect, or tune strategy rules locally?
- Or do they want to deploy their own daily automated scanner on GitHub Actions (`16:15 IST`, Mon–Fri) with Telegram alerts and the optional DeepSeek AI competitor?

If local-only, skip to **Ongoing maintenance** below. Note upfront that `archives.nseindia.com` blocks some residential and VPN IPs outside India and the US with HTTP `403`, so GitHub Actions US runners are the reliable place to execute live NSE scans.

### Stage 3: Deploy the user’s own fork on GitHub Actions

Guide the deployment cleanly without making the user run CLI commands:

1. **Fork or create repo:** Check `gh auth status`. Help fork `hsutaiyu/sentinel` (or push to a private repo if they prefer).
2. **Reset virtual ledgers (ask first):** Ask whether they want a fresh ₹1,00,000 ledger for both Mechanical and DeepSeek. If yes, reset `state/positions.yaml` (`last_candle_date: null`, `positions: []`) and `state/ai_positions.yaml` (`positions: []`) and commit.
3. **Wire secrets (never commit `.env`):**
   - **Paper-only mode (zero secrets):** `.github/workflows/sentinel.yml` automatically falls back to `--no-send` when Telegram secrets are absent, updating `state/*.yaml` daily without failing.
   - **Telegram alerts:** Ask the user to create a bot with `@BotFather`, add it to their Telegram group, and send `/start@<bot_username>`. Put the bot token in local gitignored `.env` temporarily (or pass it in env) and run `.venv/bin/python -m sentinel.notify.telegram_setup chats` to discover the negative-integer group chat ID.
   - **Optional DeepSeek AI Trader:** Ask if they want to add `SENTINEL_DEEPSEEK_API_KEY`.
   - Set repository Actions secrets via `gh secret set` (or guide them to **Settings → Secrets and variables → Actions**): `SENTINEL_TELEGRAM_BOT_TOKEN`, `SENTINEL_TELEGRAM_CHAT_ID`, and optionally `SENTINEL_DEEPSEEK_API_KEY`.
4. **Enable workflows and run a smoke test:** Ensure GitHub Actions is enabled on the fork, trigger `sentinel.yml` with `dry_run=true` (`gh workflow run sentinel.yml -f dry_run=true`), inspect the run log, and report whether NSE listings, Yahoo Finance candles, strategies, and alert rendering succeeded.

---

## Ongoing maintenance

Whenever the user asks in plain language:
- **Inspect health or scorecard:** Run `.venv/bin/python -m sentinel --doctor` or `--scorecard --no-send` (safe anytime; never pushes state).
- **Tune breakout rules:** Edit YAML thresholds in `rules/{fresh_ipo_box,ipo_base_breakout,darvas_box}.yaml`, run `ruff` and `pytest`, and push.
- **Add or exclude specific NSE symbols:** Update `state/universe.yaml` and push.
- **Drop a paper position:** Remove the entry from `state/positions.yaml` or `state/ai_positions.yaml` and push.
- **One-runner rule:** Never commit live scan state locally on a repo where the GitHub Actions cron is active; let `sentinel-bot` own scheduled state commits on `main` so runs never collide.
