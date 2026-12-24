# Deploying Sentinel for free (GitHub Actions)

Sentinel is a **daily batch job**, so it doesn't need a server. A GitHub
Actions scheduled workflow runs it every trading day for free:

- Public repo → unlimited Actions minutes.
- Private repo → 2000 min/month free; a ~3-minute daily run uses ~90/month.

Total time: ~5 minutes.

## 1. Push to GitHub

Create a repo and push this code. Public or private is fine (secrets stay out of
the repo either way).

## 2. Add the Telegram secrets

**Repo → Settings → Secrets and variables → Actions → New repository secret:**

- `SENTINEL_TELEGRAM_BOT_TOKEN`
- `SENTINEL_TELEGRAM_CHAT_ID`
- `SENTINEL_DEEPSEEK_API_KEY` *(optional — enables the head-to-head DeepSeek AI Trader experiment)*

These are injected as env vars on each run; they never touch the code or repo.

## 3. Find your group's chat id (locally, once)

```bash
python -m sentinel.notify.telegram_setup chats
```

Add the bot to your group, send `/start@your_bot_username` in it, run the helper
again, and copy the negative-number chat id into the secret.

## 4. That's it

The schedule in `.github/workflows/sentinel.yml` runs **Mon–Fri at 10:45 UTC
(16:15 IST)**. Every run rebuilds the watchlist (recent main-board listings up
to 4 months / 2–120 days old) from the NSE equity master.

To test immediately: **Actions → sentinel → Run workflow → Run workflow.**

## State (how it persists without a database)

Positions and universe overrides live in `state/*.yaml`, and the workflow
commits them back to the repo after each run. Git is the (free) persistence
layer — versioned, auditable, zero extra services. To drop a position you didn't
take, delete its line in `state/positions.yaml` and push.

## House rules

- **Run exactly one instance.** Don't schedule `python -m sentinel` locally too —
  the Actions job is the single runner. (Local `--no-send` runs are fine.)
- The Telegram token lives only in Actions secrets — never in `.env` committed
  to the repo.
- To tune a strategy, edit `rules/*.yaml` and push; no code change needed.

## Troubleshooting

- **No alerts / job failing**: open the run in Actions → sentinel → expand
  "Run Sentinel" → read the log. It logs every stage (universe, candles,
  triggers, positions).
- **"telegram not configured"** in the log: a secret is missing or misnamed.
- **Data source issues**: run `python -m sentinel --doctor` locally to verify
  rules, state, Telegram config, NSE equity master reachability, and Yahoo
  Finance candles. On NSE trading holidays (when no new daily candle exists),
  Sentinel skips the scan quietly without spamming the group.
