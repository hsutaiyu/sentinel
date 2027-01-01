# Deploying Sentinel on GitHub Actions

Sentinel runs as a daily batch job, so you need no server and no hosted database. GitHub Actions triggers the scan Monday through Friday at **10:45 UTC (16:15 IST)** and commits `state/*.yaml` back to your repository.

> **Agent-assisted option:** If you use Claude Code, Codex, Antigravity, Hermes, or Cursor, point your agent at [AGENTS.md](AGENTS.md) and it walks through all four steps below on your behalf. Use this guide when deploying manually or checking the exact secrets and operating rules.

- **Public fork:** Unlimited GitHub Actions minutes.
- **Private repository:** 2,000 free minutes per month (a 2- to 3-minute weekday scan consumes roughly 60 minutes per month).

## 1. Fork or clone the repository

Fork `hsutaiyu/sentinel` to your own GitHub account, or push a fresh copy to a private repository.

## 2. Reset the paper ledgers

To start your own ₹1,00,000 virtual portfolios from scratch instead of continuing the existing trades, overwrite both state files and commit:

```yaml
# state/positions.yaml
last_candle_date: null
positions: []
```

```yaml
# state/ai_positions.yaml
positions: []
```

## 3. Add Actions secrets

Open **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret | Required | Purpose |
| --- | --- | --- |
| `SENTINEL_TELEGRAM_BOT_TOKEN` | Optional* | Bot token from [@BotFather](https://t.me/BotFather) |
| `SENTINEL_TELEGRAM_CHAT_ID` | Optional* | Target group or direct-message chat ID (negative integer for groups) |
| `SENTINEL_DEEPSEEK_API_KEY` | Optional | Enables the optional DeepSeek AI Trader competitor |

*\*When Telegram secrets are absent, `.github/workflows/sentinel.yml` automatically falls back to paper-only mode (`--no-send`), updating `state/*.yaml` without failing the job.*

### Discover your Telegram group chat ID

```bash
cp .env.example .env   # paste SENTINEL_TELEGRAM_BOT_TOKEN
python -m sentinel.notify.telegram_setup chats
```

Add the bot to your Telegram group, send `/start@your_bot_username` inside the group, run the helper again, and copy the negative-number chat ID into `SENTINEL_TELEGRAM_CHAT_ID`.

## 4. Enable workflows and run a smoke test

1. Open the **Actions** tab on your fork and enable workflows if GitHub paused them.
2. Open **sentinel → Run workflow**, check **`dry_run: true`**, and click **Run workflow**.
3. Expand **Run Sentinel** in the job log to confirm NSE listing downloads, candle fetches, strategy checks, and rendered alert output.

Once the dry run succeeds, the weekday `16:15 IST` schedule runs automatically.

## Operating rules

- **Keep one runner:** Let GitHub Actions own state commits so local runs never race `sentinel-bot`. Local `--scorecard --no-send` and `--doctor` runs are always safe because they never push state.
- **Tune setups in YAML:** Edit parameters inside `rules/*.yaml` and push; no Python edit is required.
- **Drop a paper trade:** Remove its entry from `state/positions.yaml` or `state/ai_positions.yaml` and push.
- **Holiday protection:** Sentinel stores `last_candle_date` in `state/positions.yaml` and exits quietly on NSE market holidays or duplicate cron runs without spamming Telegram.

## Troubleshooting

- **Workflow logs say paper-only mode:** Verify both `SENTINEL_TELEGRAM_BOT_TOKEN` and `SENTINEL_TELEGRAM_CHAT_ID` exist under **Repository secrets** rather than Environment secrets.
- **Local `nse master` check fails with HTTP `403`:** `archives.nseindia.com` blocks some IP ranges outside India and the US; trigger the smoke test on GitHub Actions or run from an allowed network.
- **Check every dependency locally:** Run `python -m sentinel --doctor` to test rule files, state loading, credentials, NSE equity master reachability, and Yahoo Finance candles.
