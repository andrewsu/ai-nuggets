---
name: setup
description: Guided first-time setup for AI Nuggets, a personal AI-written literature podcast. Walks the user through prerequisites, choosing a text-to-speech service and API key, Cloudflare R2 hosting for the audio and RSS feed, creating the first show, making a first episode, subscribing in a podcast app and scheduling daily runs. Use when the user wants to set up, install, configure or start AI Nuggets or "my own research podcast", or when another ai-nuggets skill finds setup incomplete.
---

# Set up AI Nuggets

Plugin scripts folder: `${CLAUDE_PLUGIN_ROOT}/scripts` (called `<scripts>` below).
Tool: `python3 <scripts>/nuggets.py`. Workspace: `$AI_NUGGETS_HOME`, default
`~/nuggets`.

You are guiding someone who may not be technical. Work through the steps
in order, one at a time. Before each step, say in a sentence or two what it
is for and what it will cost them. Run commands yourself where you can, and
check each step worked before moving on. The setup is re-runnable: start
with `nuggets.py doctor` and skip any step that already passes.

**Secrets rule:** never ask the user to paste an API key or token into the
chat. Keys go into the workspace's `.env` file, which the user edits
themselves. Never print `.env` contents.

## Step 1: Explain the plan (briefly)

Tell the user what they are getting and what it costs:

- Each day Claude scans new papers/news for their interests, reads the best
  item, and writes a script. That uses their own Claude plan; research-heavy
  runs are not small.
- A text-to-speech service turns the script into audio. Mistral,
  ElevenLabs and OpenAI all charge per character; a 5-minute daily episode
  (~5,000 characters) usually fits a free or entry tier, but check current
  pricing on the provider's site.
- Cloudflare R2 hosts the mp3s and the RSS feed. R2's free tier (10 GB
  storage, no download fees) covers years of daily episodes.
- The feed lives at a public but unguessable URL. Anyone with the link can
  listen, so don't share it if the show narrates paywalled material.

## Step 2: Prerequisites

Run `python3 <scripts>/nuggets.py doctor` (it works before init; it will
report the workspace as missing). Needed: Python 3.8+, `ffmpeg`/`ffprobe`,
Node.js 18+ (`npx`). Give the install command for their OS if something is
missing (macOS: `brew install ffmpeg node`; Ubuntu/Debian:
`sudo apt install ffmpeg nodejs npm`; Windows: suggest WSL). Ask before
running any install command that needs `sudo`.

Then create the workspace: `python3 <scripts>/nuggets.py init`. If the user
wants it somewhere other than `~/nuggets`, they must set `AI_NUGGETS_HOME`
in their shell profile first; default is simplest.

## Step 3: Text-to-speech

Help them pick a provider (ask with options):

- **Mistral (recommended default)**: good quality, inexpensive; the voice
  the original AI Nuggets shows use. Key: console.mistral.ai → API Keys.
- **ElevenLabs**: most natural voices, more expensive. Key: elevenlabs.io
  → profile → API Keys.
- **OpenAI**: good quality, flexible style instructions. Key:
  platform.openai.com → API keys.
- **Local server (advanced)**: free, private, runs an open model such as
  Kokoro on their own computer via any OpenAI-compatible speech server.
  Only offer it to users comfortable running Docker or Python services.

Then:

1. Ask them to open `~/nuggets/.env` in a text editor (give the exact
   command for their OS, e.g. `open -e ~/nuggets/.env` on macOS), paste the
   key after the matching `=`, and save. Wait for them to confirm.
2. `nuggets.py config set tts.provider <provider>`.
3. `nuggets.py doctor --online` to confirm the key is accepted.
4. Voices: `nuggets.py voices` lists options (ElevenLabs lists the
   account's voices). Make a sample with
   `nuggets.py tts-sample --voice <id>` (add `--speed 1.1` etc. to try
   pacing) and have them play `~/nuggets/.scratch/sample.mp3`. Iterate
   until they like it, then save with `config set tts.voice <id>` and
   `config set tts.speed <n>`.

For a local server: `config set tts.provider local`,
`config set tts.url http://localhost:8880/v1/audio/speech` (their server's
URL), and the model/voice names their server uses.

## Step 4: Cloudflare R2 hosting

Explain: Cloudflare is where the podcast files live so their podcast app can
download them. They need a free Cloudflare account (dash.cloudflare.com
sign-up). R2 must be enabled once in the dashboard (R2 Object Storage →
get started); Cloudflare may ask for a payment method even for the free
tier.

All commands run from the workspace folder:

1. Login: tell the user to run `npx wrangler login` themselves (it opens a
   browser to approve access). If you run it for them, it may hang waiting
   for the browser. Confirm with `npx wrangler whoami`.
2. Bucket: pick a name (lowercase, e.g. `ai-nuggets-<something>`) and run
   `npx wrangler r2 bucket create <name>`. If the name is taken, try another.
3. Public access: `npx wrangler r2 bucket dev-url enable <name>` (confirm
   the prompt with the user's approval), then
   `npx wrangler r2 bucket dev-url get <name>` to read the
   `https://pub-….r2.dev` address. (A custom domain on a Cloudflare-managed
   zone also works: `npx wrangler r2 bucket domain add`; offer it only if
   they already have one.)
4. Save: `nuggets.py config set publish.bucket <name>` and
   `nuggets.py config set publish.public_base_url https://pub-….r2.dev`
   (no trailing slash).
5. Verify: `nuggets.py upload-test` must print OK. If it reports a non-200
   status, public access is not on or the URL is wrong.

If they want to try everything before setting up Cloudflare, they can use
`config set publish.backend local` temporarily (episodes are written to
`~/nuggets/public/` and can be played locally but not subscribed to).

## Step 5: First show

Run the `new-show` skill: it interviews the user about their interests and
writes the show's brief.

## Step 6: First episode

Run the `make-episode` skill for the new show, interactively, so the user
can see what happens. Then ask them to listen and react. Fold feedback into
the brief (or `notes.md`) right away.

## Step 7: Subscribe

Give them the feed URL (`nuggets.py list-shows`). Most podcast apps can add a
show by URL: Apple Podcasts (Library → … → Follow a Show by URL), Overcast
(+ → Add URL), Pocket Casts (Search → paste URL), AntennaPod (Add podcast →
by RSS address). Spotify does not support private RSS feeds.

## Step 8: Daily schedule

Run the `schedule` skill.

## Finish

Run `nuggets.py doctor --online` one last time and summarize: the show(s),
the feed URL, the schedule, where to edit the brief
(`~/nuggets/shows/<slug>/PROMPT.md`), and that they can just ask Claude to
change the show ("fewer clinical trials, more methods papers").
