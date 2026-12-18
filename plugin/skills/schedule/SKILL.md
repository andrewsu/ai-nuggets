---
name: schedule
description: Set up, change or remove the daily automatic run that makes new AI Nuggets podcast episodes on the user's computer (a systemd timer on Linux, launchd on macOS, cron as a fallback), including one catch-up run when the computer was off at the scheduled time. Use when the user wants episodes made automatically every morning, wants to change the time or which shows run, or wants to stop the schedule.
---

# Schedule daily episodes

Plugin scripts folder: `${CLAUDE_PLUGIN_ROOT}/scripts` (called `<scripts>` below).
Tool: `python3 <scripts>/nuggets.py`. Workspace: `$AI_NUGGETS_HOME`, default
`~/nuggets`.

## How the schedule behaves

Explain this briefly before installing:

- Episodes are made on this computer at the chosen time. Pick a time a few
  hours before the user usually listens; runs take 10–30 minutes per show.
- **Missed times are caught up once.** If the computer is off or asleep at
  the scheduled time, one run happens when it next starts, wakes or logs in.
  However many days were missed, that is still one episode, not one per day.
  The sources look back 3–5 days, so little is lost.
- **Never two episodes for one day.** The runner makes at most one attempt
  per show per day, and skips any show that already has an episode today
  (for example, one the user made by hand).
- After boot or wake it waits up to 5 minutes for the network before giving up
  until the next trigger.
- Each run is a headless Claude Code session (`claude -p`) in the workspace.
  Permissions come from the workspace's `.claude/settings.json`: web
  search/fetch, editing files under `shows/`, and running `python3` and `curl`.
  Show the user that file so they know what an unattended run may do.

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
   writes `~/nuggets/run-daily.sh` plus the scheduler files in
   `~/nuggets/scheduler/`, and prints the install and removal commands.
   It picks the scheduler automatically:
   - **Linux with systemd:** a user timer with `Persistent=true`.
   - **macOS:** a launchd agent that also runs at login (`RunAtLoad`), so a
     Mac that was shut down catches up too.
   - **Otherwise (no systemd, e.g. some WSL setups):** cron, started at boot
     and every 30 minutes. The runner's own checks keep it to one run a day.
   Override with `--scheduler systemd|launchd|cron` if needed.
2. Show the user the install command and ask before running it, since it
   changes their scheduler. Then run it.
3. **systemd only:** a user timer runs only while the user has a session.
   On a laptop or desktop they log into, that's fine. On an always-on machine
   they rarely log into, offer `loginctl enable-linger "$USER"` (explain it
   first). Check with `systemctl --user list-timers ai-nuggets.timer`.
4. Offer a test: `~/nuggets/run-daily.sh --force` runs now, ignoring the time
   of day (it still won't make a second episode for today). Check
   `~/nuggets/logs/<date>.log` afterwards.

## Change or remove

- New time or shows: re-run `nuggets.py schedule ...` and re-run the printed
  install command (it replaces the old entry).
- Remove: run the removal command `schedule` printed. For reference:
  - systemd: `systemctl --user disable --now ai-nuggets.timer`, then delete
    `~/.config/systemd/user/ai-nuggets.service` and `ai-nuggets.timer`.
  - macOS: `launchctl unload ~/Library/LaunchAgents/org.ai-nuggets.daily.plist`,
    then delete that file.
  - cron: `crontab -l | grep -v run-daily.sh | crontab -`.

## Alternative: cloud scheduled tasks

If their Claude plan offers scheduled tasks for Claude Code on the web,
runs can happen in the cloud instead, with no computer left on. That needs
the workspace in a (private) GitHub repository, the API keys stored as
environment secrets, and the TTS and Cloudflare hosts allowed in the
environment's network settings. Mention it as an option; the local schedule
is the supported path in this version.
