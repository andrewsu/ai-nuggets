---
name: make-episode
description: Produce today's AI Nuggets podcast episode for one of the user's shows. Finds fresh literature/news per the show's brief, reads the full text, writes an audio script, synthesizes speech and publishes it to the show's podcast feed. Use when the user says "make today's episode", "run my podcast", "do an episode of my show", or when a scheduled run asks for an episode.
argument-hint: "[show-slug]"
---

# Make an episode

Plugin scripts folder: `${CLAUDE_PLUGIN_ROOT}/scripts` (called `<scripts>` below).
The command-line tool is `python3 <scripts>/nuggets.py`. Workspace:
`$AI_NUGGETS_HOME`, default `~/nuggets`. Run commands from the workspace and
put every temporary file in its `.scratch/` folder, never elsewhere.

## 0. Pick the show and check readiness

1. `python3 <scripts>/nuggets.py list-shows`. Use the show named in the
   request (argument: `$ARGUMENTS`). If none was named and there is exactly
   one show, use it; if several, ask which (in an unattended run, do all of
   them, one after another).
2. If the workspace or show does not exist, or publishing is not configured,
   stop and tell the user to run the `setup` skill. Unattended: print the
   reason and stop.
3. Today's date: `date +%F`. The episode basename is
   `YYYY-MM-DD-<short-kebab-slug>`; the script goes to
   `shows/<slug>/scripts/<basename>.md`.

## 1. Read the brief and the history

Read, in full:

- `shows/<slug>/PROMPT.md`: audience, sources, windows, format. It
  overrides anything generic here.
- `shows/<slug>/notes.md`: listener feedback and deferred items. Feedback
  there beats your own taste.
- Past episodes: `python3 <scripts>/nuggets.py shipped <slug> --days 60`.
  **Never feature an item that already shipped.** If an episode already
  shipped today, you are making a bonus episode: same sources and windows,
  just exclude what shipped. If nothing is left, don't make one.
- [references/writing.md](references/writing.md) and
  [references/sources.md](references/sources.md), before you start.

## 2. Find candidates

Sweep every source the brief lists, within each source's recency window.
Pull complete listings and filter them, rather than sampling. Discard
spurious keyword matches ("chemical agent" for "agent"). A source that fails
after one retry is skipped and noted; it never aborts the run.

Shortlist the strongest candidates for this audience. Choose the pick(s) the
brief's format calls for, then **read the full text** of each one (see
writing.md). An item whose full text you cannot read is not eligible today;
move to the next candidate. Add not-yet-available items to the "Deferred"
list in `notes.md`.

If nothing fresh clears the bar, **skip the day**: append one line to
`notes.md` ("YYYY-MM-DD skipped: reason"), tell the user, and stop. That is
a normal outcome. Never reach back past the window to fill an episode.

## 3. Write the script

Write `shows/<slug>/scripts/<basename>.md` in exactly this format:

```markdown
---
title: Lead with the system or finding — then why it matters
summary: Two or three plain sentences for the podcast app's episode list.
link: https://primary-source-url-you-opened
---

## Show notes

What the episode covers, with the source(s): title, venue, date, and the
link for each item. Plain text with URLs is fine.

## Script

The spoken text, written for the ear.
```

- Keep `title`, `summary` and `link` each on a single line.
- Respect the brief's length cap: count words in the `## Script` section
  (`wc -w` on a copy) and cut if over. Compression is the editorial work.
- Follow every rule in writing.md: no URLs or IDs in the script, no
  markdown in the script, no pseudo-headings, spell out symbols.

Re-read the script once as a listener would before going on.

## 4. Produce and publish

```
python3 <scripts>/nuggets.py produce <slug> shows/<slug>/scripts/<basename>.md
```

This checks the links, synthesizes the audio (several minutes; run it in
the foreground and wait, don't background and poll), uploads the mp3, and
updates and uploads the feed.

- Broken link: fix the URL in the script (find the real one) and re-run.
- `USAGE LIMIT`: the monthly text-to-speech limit would be exceeded, so no
  audio was made. Don't retry. Add a dated line to `notes.md`, and tell the
  user (unattended: say it in the final summary) what `nuggets.py usage`
  shows and their options: wait for next month, raise the limit, or switch
  provider. Once resolved, `nuggets.py produce` on the same script finishes
  the episode.
- `USAGE WARNING` lines: the episode was made; repeat the warning in your
  final summary so the user sees it.
- Other TTS failures: read the error. A rejected key or missing provider config
  means setup is incomplete; tell the user to run the `doctor` skill. For
  transient errors, re-run once.
- Upload failure: usually Cloudflare login. Tell the user to run
  `npx wrangler login` in the workspace (interactive) or add a
  `CLOUDFLARE_API_TOKEN` to `.env`. The mp3 and script stay on disk; once
  fixed, `nuggets.py publish <slug> <script>` finishes the job without
  re-synthesizing.

## 5. Report

End with a short summary: the episode title, its length, the feed URL, this
month's text-to-speech usage (`nuggets.py usage`, one line), and
a terse candidate funnel: per source, how many items were scanned and how
many survived filtering; the shortlist (title + URL, one line each) with the
pick(s) marked; and any source that failed and how. In an interactive
session, offer to adjust the show's brief if the user has feedback, and
record feedback in `notes.md`.
