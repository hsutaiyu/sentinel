# Deploying Sentinel on GitHub Actions (Free, ~5 Minutes)

Sentinel is a daily batch job, so it does not need a server or database. GitHub Actions runs it every trading day at **10:45 UTC (16:15 IST)** and commits `state/*.yaml` back to git.

- **Public fork:** Unlimited GitHub Actions minutes.
- **Private repo:** 2,000 free minutes/month (a ~2–3 minute daily run uses ~60 minutes/month).

## 1. Fork (or clone & push) the repository

Fork `hsutaiyu/sentinel` to your GitHub account, or push a fresh copy to your own private repository.

## 2. Reset the paper ledgers (optional)

If you want to start fresh at ₹1,00,000 instead of inheriting the existing paper-trading history, reset the files under `state/` and commit:

```yaml
# state/positions.yaml
last_candle_date: null
positions: []
```

```yaml
# state/ai_positions.yaml
positions: []
```

## 3. Add repository secrets

Open **Repo → Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret | Required? | Purpose |
| --- | --- | --- |
| `SENTINEL_TELEGRAM_BOT_TOKEN` | Optional* | Bot token from [@BotFather](https://t.me/BotFather) |
| `SENTINEL_TELEGRAM_CHAT_ID` | Optional* | Target group or DM chat ID (negative integer for groups) |
| `SENTINEL_DEEPSEEK_API_KEY` | Optional | Enables the head-to-head DeepSeek AI Trader experiment |

*\*If Telegram secrets are omitted, `.github/workflows/sentinel.yml` automatically falls back to paper-only mode (`--no-send`), updating `state/*.yaml` without failing.*

### Finding your Telegram group chat ID (locally, once)

```bash
cp .env.example .env   # paste SENTINEL_TELEGRAM_BOT_TOKEN
python -m sentinel.notify.telegram_setup chats
```

Add the bot to your group, send `/start@your_bot_username` in the group, run the command again, and copy the negative-number chat ID into `SENTINEL_TELEGRAM_CHAT_ID`.

## 4. Enable Actions and run a smoke test

1. Open the **Actions** tab on your fork and enable workflows if GitHub paused them.
2. Select **sentinel → Run workflow**, check **`dry_run: true`**, and click **Run workflow**.
3. Expand **Run Sentinel** in the workflow log to verify universe fetching, candle downloads, strategy scanning, and rendered preview alerts.

Once the smoke test looks good, the daily `Mon–Fri 10:45 UTC (16:15 IST)` cron takes over automatically.

## Operational Notes

- **Run one instance only:** Let GitHub Actions own state commits so local runs do not collide with `sentinel-bot`. Local `--scorecard --no-send` and `--doctor` checks are always safe.
- **Edit strategies without code changes:** Tune setup thresholds in `rules/*.yaml` and push.
- **Remove a paper position:** Delete its entry from `state/positions.yaml` (or `state/ai_positions.yaml`) and push.
- **NSE holidays:** Sentinel tracks `last_candle_date` in `state/positions.yaml` and exits quietly on holidays or duplicate triggers without spamming Telegram.

## Troubleshooting

- **Job runs in paper-only mode:** Check that both `SENTINEL_TELEGRAM_BOT_TOKEN` and `SENTINEL_TELEGRAM_CHAT_ID` are set under **Actions secrets** (not Environment secrets).
- **Local `nse master` fails with HTTP 403:** `archives.nseindia.com` blocks some non-India/non-US IPs; run via GitHub Actions or from an allowed network.
- **Verify everything locally:** Run `python -m sentinel --doctor` to test rules, state, Telegram config, NSE master reachability, and Yahoo Finance candles.
