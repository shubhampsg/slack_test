# Weekly Slack Summary Automation

This repo contains a small Python utility that summarizes your last seven
days of personal Slack (IM / group DM) messages and posts the recap into the
`cursor-test-pvt` channel. Wire it up to a weekly cron job, GitHub Action, or
any other scheduler to keep the updates flowing automatically.

## Prerequisites

1. **Slack App**
   - Create a Slack app in your workspace and install it to your user account.
   - Generate a **User OAuth Token** with scopes:
     - `im:history`, `mpim:history`, `users:read`, `users:read.email`,
       `conversations:read`.
   - Generate a **Bot OAuth Token** with scopes:
     - `chat:write`, `im:history`, `mpim:history`, `conversations:read`.
     - (You can reuse the user token for posting if desired.)
2. **Environment**
   - Python 3.10+
   - Install dependencies: `pip install -r requirements.txt`

## Configuration

Set the following environment variables before running the script:

| Variable | Required | Description |
| --- | --- | --- |
| `SLACK_USER_TOKEN` | ✅ | User OAuth token used to read your DM history. |
| `SLACK_BOT_TOKEN` | Optional | Bot token used to post the summary (defaults to `SLACK_USER_TOKEN`). |
| `SUMMARY_CHANNEL` | Optional | Channel ID or name to receive the summary (`cursor-test-pvt` default). |
| `LOOKBACK_DAYS` | Optional | Number of days to summarize (defaults to 7). |
| `MAX_SNIPPETS_PER_CHAT` | Optional | How many recent messages to surface per conversation (default 3). |
| `MAX_CONVERSATIONS` | Optional | Cap on the number of conversations in the summary (default 10). |

A `.env` helper is not provided, but you can export these variables or use any
secrets manager/runner of your choice.

## Usage

Dry-run (prints the message instead of posting):

```bash
python scripts/weekly_summary.py
```

Post the recap to Slack:

```bash
python scripts/weekly_summary.py --post
```

Optional flags:

- `--channel`: override the target channel without touching env vars.
- `--lookback-days`: override the history window for ad-hoc runs.

## Automation Ideas

- **Cron**: add an entry such as `0 14 * * MON /usr/bin/python …/weekly_summary.py --post`.
- **GitHub Actions**: create a scheduled workflow that sets the environment
  variables via repository secrets and invokes the script.
- **Cursor background agents**: point the agent to this repo, provide the
  required tokens as secrets, and run the script on a weekly cadence.

Feel free to tweak the summarization logic in `scripts/weekly_summary.py`
to better match your tone or include additional metadata (reactions,
thread counts, etc.).
