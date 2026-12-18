# Text-to-speech options

**As of December 2026.** Prices and models in this field change every few
months. Always offer to check current pricing with a web search (see the end
of this file), and say this guide's date when quoting from it.

## How much audio people actually need

Spoken English runs about 150 words a minute, which is roughly **1,000
characters of script per minute** of audio. Providers bill per character.

| Schedule | Characters a month |
|---|---|
| 5-minute episode, weekdays | ~110,000 |
| 5-minute episode, daily | ~150,000 |
| 10-minute episode, daily | ~300,000 |
| 20-minute episode, weekly | ~87,000 |

Run `nuggets.py tts-costs --minutes <N> --per-week <N>` for the user's own
schedule; it prints a cost estimate for every option below.

## Free options

| Option | Plugin setting | What it takes | Quality and control |
|---|---|---|---|
| **Google Cloud Chirp 3 HD** (the default) | `google` | A Google Cloud account with billing turned on (a card on file), the Text-to-Speech API enabled, and an API key. About 15 minutes of clicking. | Natural, modern voices (around 30 English voices, many languages). Little style control beyond picking the voice and speed. **1 million free characters a month** covers a daily episode of up to ~30 minutes. |
| **Google Cloud Standard / WaveNet** | `google` with a Standard or WaveNet voice | Same as above | Older, noticeably more synthetic. 4 million free characters a month for Standard voices (1–4 million for WaveNet; sources differ). Only worth it for very long or frequent episodes. |
| **Kokoro on your own computer** | `local` | Docker, plus a small always-on server (`docker run -d --restart unless-stopped -p 8880:8880 ghcr.io/remsky/kokoro-fastapi-cpu:latest`). Runs on an ordinary CPU, including Macs. | Pleasant but a little flat over long passages. About 50 preset voices, no cloning. Fully private, no account, no cost. The server must be running when scheduled episodes are made. |
| **Voxtral on your own GPU** | `local` | An NVIDIA GPU with at least 16 GB of memory, and vLLM. This is what the original AI Nuggets server uses. | Very natural. Preset voices. Licensed for **non-commercial use only** (CC BY-NC 4.0). |
| **Other open models** (Chatterbox, Qwen3-TTS) | `local` | A GPU, and a server that offers an OpenAI-compatible `/v1/audio/speech` endpoint. | Expressive, and can clone a voice from a short sample. Only for users comfortable running model servers. |

Google's free allowance resets monthly and Google bills automatically past
it. The plugin can track usage and stop before the allowance runs out
(`nuggets.py usage --enable`; setup offers it), but it only sees this
workspace's usage, so also suggest a budget alert in the Google Cloud console.
Each Google voice family has its own allowance: Chirp 3 HD 1 million
characters a month, Neural2 1 million, WaveNet 1–4 million (sources differ;
the plugin assumes 1 million), Standard 4 million.

## Paid options

| Option | Plugin setting | Typical cost, daily 5-minute episode | Quality and control |
|---|---|---|---|
| **Mistral Voxtral** (simplest paid option) | `mistral` | ~$2–2.50 a month ($13–16 per million characters) | Natural; the voice the original AI Nuggets shows use (`en_paul_neutral`). Few preset voices. Sign-up and a key take 5 minutes. A newer model, `voxtral-mini-tts-3-0`, is cheaper ($13 vs $16 per million); play a test clip before switching, since voice names may differ. |
| **ElevenLabs** (best voices) | `elevenlabs` | ~$7 a month with Flash/Turbo models, ~$12–15 with the top models (API rates $40–100 per million characters). Plans: free is 10,000 credits a month (about two episodes); Creator is $22 a month for 121,000 credits. | The most natural and expressive voices, a large voice library, voice cloning and pronunciation control. The most expensive by far. |
| **Google Cloud beyond the free tier** | `google` | Free for most schedules; Chirp 3 HD is $30 per million characters past the first million. | As above. |

**Not recommended: OpenAI.** OpenAI has announced that its speech models
(`gpt-4o-mini-tts`, `tts-1`) shut down on January 6, 2027, and their
replacement does not work with the standard speech endpoint the plugin uses.
The `openai` setting still exists for anyone already using it, but don't set
up new users on it.

## How to recommend

Ask how long and how often they want episodes, then run `tts-costs`. Then:

**Google Chirp 3 HD is the default** and the right choice for most people:
the voices are among the most natural available, and the free allowance
covers almost any personal schedule. Recommend something else only when:

- **They won't put a card on file with Google, or find Google Cloud's setup
  too much** → Mistral (a few dollars a month, 5-minute setup), or Kokoro if
  they can run Docker and want it free.
- **"I want it to sound as good as possible"** → ElevenLabs. Mention the cost.
- **Privacy matters, or they have a GPU** → a local model.

Whatever they choose, make a test clip before committing, and remind them
they can switch any time (`config set tts.provider ...`), or set a different
voice for each show.

## Getting a key

- **Google:** console.cloud.google.com → create a project → Billing (link a
  billing account) → APIs & Services → Library → enable "Cloud Text-to-Speech
  API" → APIs & Services → Credentials → Create credentials → API key →
  restrict the key to the Cloud Text-to-Speech API. Variable:
  `GOOGLE_TTS_API_KEY`. Voices look like `en-US-Chirp3-HD-Charon`
  (`nuggets.py voices --provider google` lists them).
- **Mistral:** console.mistral.ai → API Keys. Variable: `MISTRAL_API_KEY`.
  Mistral may ask for a payment method before speech works.
- **ElevenLabs:** elevenlabs.io → profile → API Keys. Variable:
  `ELEVENLABS_API_KEY`. `nuggets.py voices --provider elevenlabs` lists the
  account's voices.
- **Local:** no key. Set `tts.provider local`, `tts.url` (e.g.
  `http://localhost:8880/v1/audio/speech` for Kokoro), and the `tts.model` /
  `tts.voice` names the server uses (Kokoro: `kokoro`, `af_heart`; list voices
  with `curl http://localhost:8880/v1/audio/voices`).

## Checking for newer options

Offer this to the user. If they accept, use web search for: current pricing
pages of Mistral, Google Cloud Text-to-Speech and ElevenLabs; "best open
source TTS model" in the current year; and any deprecation notices for the
models above. Summarize changes against this guide, cite the pages, and
recompute the costs. A provider the plugin has no setting for can still be
used if it offers an OpenAI-compatible speech endpoint (`local` with its URL);
otherwise say it would need support added to the plugin.
