---
name: doctor
description: Diagnose and fix problems with an AI Nuggets podcast setup — missing episodes, failed scheduled runs, text-to-speech or upload errors, a feed that won't load in a podcast app, or expiring logins. Use when the user says their podcast didn't update, an episode is missing, or something about AI Nuggets is broken.
---

# Diagnose AI Nuggets

Plugin scripts folder: `${CLAUDE_PLUGIN_ROOT}/scripts` (called `<scripts>` below).
Tool: `python3 <scripts>/nuggets.py`. Workspace: `$AI_NUGGETS_HOME`, default
`~/nuggets`.

1. Run `python3 <scripts>/nuggets.py doctor --online` and read every line.
2. If a scheduled run is in question, read the latest
   `~/nuggets/logs/<date>.log` (and `logs/launchd.log` on macOS). Look at
   the end of each show's section.
3. Fix what you find, explaining each fix in plain words. Common causes:

| Symptom | Likely cause | Fix |
|---|---|---|
| Log shows "Failed to authenticate" / "OAuth" | Claude login expired | User runs `claude setup-token`, puts the token in `.env` as `CLAUDE_CODE_OAUTH_TOKEN` |
| Log is empty or the job never ran | Scheduler not installed or not enabled | Check `systemctl --user list-timers ai-nuggets.timer` (Linux), `launchctl list \| grep ai-nuggets` (macOS) or `crontab -l`; re-run the `schedule` skill |
| Ran on Linux only while logged in | systemd user timers need a session | `loginctl enable-linger "$USER"` |
| Log says "no network after 5 minutes" | Network was down at boot or wake | Nothing; the next trigger retries. Force a run with `~/nuggets/run-daily.sh --force` |
| No run today, `logs/state/<show>.attempted` has today's date | Today's one attempt already happened (and failed) | Read that day's log, fix the cause, then `~/nuggets/run-daily.sh --force` |
| Run ended with a skip note | Nothing fresh cleared the bar (normal) | Nothing; if it happens often, widen sources/keywords with the `new-show` skill |
| "permission" / tool denied in log | Unattended run needed a tool not in `.claude/settings.json` | Add the narrowest rule that covers it, with the user's OK |
| Log shows `USAGE LIMIT` / doctor shows TTS usage near or over 100% | Monthly text-to-speech limit reached | `nuggets.py usage`; wait for next month, raise the limit (`--limit pool=N`), or switch provider; then `nuggets.py produce` the stopped script |
| TTS key rejected | Wrong or revoked key, or no credit left | User updates `.env`; check the provider's billing page |
| Upload failed (auth) | wrangler login expired | `npx wrangler login`, or a `CLOUDFLARE_API_TOKEN` in `.env` |
| Feed URL returns 404 | No episode published yet, or wrong `public_base_url` | `nuggets.py upload-test`; fix `publish.public_base_url` |
| App shows no new episode, feed is fine | App caches feeds | Pull to refresh; feeds are served with a 5-minute cache |
| Episode mp3 exists locally but not in feed | Publish step failed | `nuggets.py publish <slug> shows/<slug>/scripts/<basename>.md` |

4. Re-run `doctor --online` to confirm, and summarize what was wrong and
   what changed.
