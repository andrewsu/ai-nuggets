---
name: schedule
description: Set up, change or remove the daily automatic run that makes new AI Nuggets podcast episodes, using cron (Linux) or launchd (macOS) on the user's computer. Use when the user wants episodes made automatically every morning, wants to change the time or which shows run, or wants to stop the schedule.
---

# Schedule daily episodes

Plugin scripts folder: `${CLAUDE_PLUGIN_ROOT}/scripts` (called `<scripts>` below).
Tool: `python3 <scripts>/nuggets.py`. Workspace: `$AI_NUGGETS_HOME`, default
`~/nuggets`.

## Explain the trade-offs first

- The run happens on this computer, so it must be on (macOS launchd runs a
  missed job at the next wake; cron on Linux just skips it).
- Each run is a headless Claude Code session (`claude -p`) in the workspace.
  Permissions come from the workspace's `.claude/settings.json`, which
  `init` wrote: web search/fetch, editing files under `shows/`, and running
  `python3` and `curl`. Show them that file so they know what an unattended
  run may do.
- Pick a time a few hours before they usually listen; runs take 10–30
  minutes per show.

## Claude login for unattended runs

A normal Claude Code login can expire after a few weeks, and unattended runs
cannot renew it. Recommend a long-lived token:

1. The user runs `claude setup-token` in their own terminal (interactive;
   don't run it for them).
2. They paste the printed token into `~/nuggets/.env` after
   `CLAUDE_CODE_OAUTH_TOKEN=` themselves. Never ask them to paste it in
   chat.

If they skip this, `nuggets.py doctor` warns as the normal login nears expiry.

Also make sure uploads work without a browser: if `npx wrangler whoami`
works now, the stored wrangler login usually keeps working; if scheduled
uploads fail later, the fix is a `CLOUDFLARE_API_TOKEN` (Cloudflare
dashboard → My Profile → API Tokens → create a token with "Workers R2
Storage: Edit") plus `CLOUDFLARE_ACCOUNT_ID` in `.env`.

## Install

1. `python3 <scripts>/nuggets.py schedule --time HH:MM [--shows a b]`
   writes `~/nuggets/run-daily.sh` and prints the install command for this
   OS (a crontab line, or a launchd plist to copy and load).
2. Show the user the command and ask before running it, since it changes
   their system scheduler. Then run it.
3. Offer a test: run `~/nuggets/run-daily.sh` now in the background and
   check `~/nuggets/logs/<date>.log` afterwards. It does a real run, so
   it makes and publishes an episode (if today already has one, the run
   treats it as a bonus episode or skips).

## Change or remove

- New time or shows: re-run `nuggets.py schedule ...` and re-install.
- Remove on Linux: `crontab -l | grep -v run-daily.sh | crontab -`.
- Remove on macOS:
  `launchctl unload ~/Library/LaunchAgents/org.ai-nuggets.daily.plist && rm ~/Library/LaunchAgents/org.ai-nuggets.daily.plist`.

## Alternative: cloud scheduled tasks

If their Claude plan offers scheduled tasks for Claude Code on the web,
runs can happen in the cloud instead, with no computer left on. That needs
the workspace in a (private) GitHub repository, the API keys stored as
environment secrets, and the TTS and Cloudflare hosts allowed in the
environment's network settings. Mention it as an option; the local schedule
is the supported path in this version.
