"""Text-to-speech for AI Nuggets episodes.

Stdlib only (no `requests`), so it runs under whatever `python3` cron finds.
Needs `ffmpeg` and `ffprobe` on PATH.

Providers (set `tts.provider` in config.json or a show's show.json):

  google      Google Cloud Text-to-Speech key: GOOGLE_TTS_API_KEY (default; free monthly allowance)
  mistral     Mistral Voxtral API         key: MISTRAL_API_KEY
  elevenlabs  ElevenLabs API              key: ELEVENLABS_API_KEY
  openai      OpenAI speech API           key: OPENAI_API_KEY
              (OpenAI has announced these models shut down on 2027-01-06)
  local       any OpenAI-compatible /v1/audio/speech server you run yourself
              (for example Kokoro-FastAPI or a vLLM Voxtral server); no key

The chunking, per-chunk truncation check, 429 handling and two-pass loudness
normalization are carried over from the centralized ai-nuggets pipeline,
where each one fixed a real failure.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tempfile
import time
import types
import urllib.error
import urllib.request

PROVIDER_DEFAULTS = {
    "mistral": {"model": "voxtral-mini-tts-2603", "voice": "en_paul_neutral", "chunk": 3000},
    "google": {"model": "chirp3-hd", "voice": "en-US-Chirp3-HD-Charon", "chunk": 3000},
    "elevenlabs": {"model": "eleven_multilingual_v2", "voice": "JBFqnCBsd6RMkjVDRZzb", "chunk": 2500},
    "openai": {"model": "gpt-4o-mini-tts", "voice": "coral", "chunk": 3500},
    "local": {"model": "kokoro", "voice": "af_heart", "chunk": 1000,
              "url": "http://localhost:8880/v1/audio/speech"},
}
KEY_ENV = {"mistral": "MISTRAL_API_KEY", "google": "GOOGLE_TTS_API_KEY",
           "elevenlabs": "ELEVENLABS_API_KEY", "openai": "OPENAI_API_KEY"}
GOOGLE_TTS = "https://texttospeech.googleapis.com/v1"
OPENAI_SHUTDOWN = "2027-01-06"

# Approximate list prices in US dollars per million characters, for cost
# estimates only (`nuggets.py tts-costs`). Prices change: check the provider.
PRICES_AS_OF = "December 2026"
PRICES = [
    # (provider, model/tier, $ per 1M chars, free chars per month, note)
    ("google", "Chirp 3 HD voices (default)", 30.0, 1_000_000, "needs a Google Cloud billing account"),
    ("google", "Standard voices", 4.0, 4_000_000, "older, more synthetic voices"),
    ("mistral", "voxtral-mini-tts-2603", 16.0, 0, ""),
    ("mistral", "voxtral-mini-tts-3-0 (newer)", 13.0, 0, "test a clip before switching"),
    ("elevenlabs", "Flash / Turbo (API rate)", 50.0, 10_000, "API rates $40-50/1M; free plan is 10,000 credits"),
    ("elevenlabs", "Multilingual v2 / v3 (API rate)", 100.0, 10_000, "or a plan: Creator $22/mo for 121,000 credits"),
    ("local", "Kokoro, Voxtral, etc. on your own machine", 0.0, None, "free; needs your own hardware"),
]
OPENAI_VOICES = ["alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse"]

CHUNK_RETRIES = 2
RATE_LIMIT_MAX_ATTEMPTS = 8
RATE_LIMIT_DEFAULT_WAIT = 60
# Voices run ~14-21 chars/sec. A chunk shorter than chars/25 seconds was
# almost certainly truncated by the provider, so it is retried.
MAX_CHARS_PER_SECOND = 25

# Spellings TTS voices tend to mispronounce. Shows can add their own with a
# "pronunciations" object in show.json ({"written": "spoken"}).
PRONUNCIATION_SUBS = [
    (r"\bbiorxiv\b", "bio-archive"),
    (r"\bmedrxiv\b", "med-archive"),
    (r"\bchemrxiv\b", "chem-archive"),
    (r"\barxiv\b", "archive"),
    (r"\blead compounds?\b", lambda m: m.group(0).lower().replace("lead", "leed")),
]


class HTTPError(Exception):
    def __init__(self, msg, response=None):
        super().__init__(msg)
        self.response = response


def _request(url, payload=None, headers=None, timeout=300, method=None):
    data = json.dumps(payload).encode() if payload is not None else None
    hdrs = {"User-Agent": "ai-nuggets-plugin"}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method or ("POST" if data else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        response = types.SimpleNamespace(status_code=e.code, headers=e.headers, text=body)
        raise HTTPError(f"HTTP {e.code} from {url}: {body[:500]}", response=response) from None


# ---------------------------------------------------------------- text prep

def apply_pronunciations(text, extra=None):
    for pattern, repl in PRONUNCIATION_SUBS:
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE)
    for written, spoken in (extra or {}).items():
        text = re.sub(r"\b" + re.escape(written) + r"\b", spoken, text)
    return text


_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL = re.compile(r"https?://\S+")


def spoken_text(script_body, extra_pronunciations=None):
    """Turn the `## Script` section into plain text for the voice."""
    lines = []
    for line in script_body.strip().split("\n"):
        s = line.strip()
        if s.startswith(("Paper link:", "Source:", "Link:")):
            continue
        s = _MD_LINK.sub(r"\1", s)
        s = _URL.sub("", s)
        s = re.sub(r"^#+\s*", "", s)          # stray headings
        s = re.sub(r"^[-*]\s+", "", s)        # bullets
        s = s.replace("**", "").replace("__", "")
        s = re.sub(r"(?<!\w)[*_](\S[^*_]*?)[*_](?!\w)", r"\1", s)  # *emphasis*
        lines.append(s)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return apply_pronunciations(text, extra_pronunciations)


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def chunk_text(text, max_chars):
    """Greedy-pack whole sentences into chunks of at most max_chars."""
    if len(text) <= max_chars:
        return [text]
    units = []
    for pi, para in enumerate(p.strip() for p in text.split("\n\n") if p.strip()):
        for si, sent in enumerate(_SENTENCE_SPLIT.split(para)):
            sep = "" if not units else ("\n\n" if si == 0 else " ")
            units.append((sep, sent))
    chunks, current = [], ""
    for sep, sent in units:
        candidate = current + sep + sent if current else sent
        if len(candidate) > max_chars and current:
            chunks.append(current.strip())
            current = sent
        else:
            current = candidate
    if current.strip():
        chunks.append(current.strip())
    return chunks


# ---------------------------------------------------------------- audio utils

def duration_seconds(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path]).decode().strip()
    return float(out)


def _bytes_duration(audio):
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
        tf.write(audio)
        path = tf.name
    try:
        return duration_seconds(path)
    finally:
        os.unlink(path)


def _ffmpeg(args):
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-nostats", *args],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def _measure_loudness(path):
    r = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", path,
         "-af", "loudnorm=I=-16:TP=-1:LRA=11:print_format=json", "-f", "null", "-"],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    out = r.stderr.decode()
    return json.loads(out[out.rfind("{"): out.rfind("}") + 1])


def stitch(parts, output, speed=1.0):
    """Normalize every chunk to -16 LUFS, join, smooth drift, set tempo."""
    with tempfile.TemporaryDirectory() as tmp:
        normalized = []
        for j, part in enumerate(parts):
            raw = os.path.join(tmp, f"raw{j}.audio")
            with open(raw, "wb") as fh:
                fh.write(part)
            m = _measure_loudness(raw)
            af = ("loudnorm=I=-16:TP=-1:LRA=11"
                  f":measured_I={m['input_i']}:measured_TP={m['input_tp']}"
                  f":measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}"
                  f":offset={m['target_offset']}:linear=true")
            norm = os.path.join(tmp, f"norm{j}.wav")
            _ffmpeg(["-i", raw, "-af", af, "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", norm])
            normalized.append(norm)
        manifest = os.path.join(tmp, "list.txt")
        with open(manifest, "w") as mf:
            mf.writelines(f"file '{p}'\n" for p in normalized)
        joined = os.path.join(tmp, "joined.wav")
        _ffmpeg(["-f", "concat", "-safe", "0", "-i", manifest, "-c", "copy", joined])
        af = "dynaudnorm=f=500:g=31,loudnorm=I=-16:TP=-1:LRA=11"
        if speed and float(speed) != 1.0:
            af = f"atempo={float(speed)}," + af
        os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
        _ffmpeg(["-i", joined, "-af", af, "-ac", "1", "-ar", "44100", "-b:a", "96k", output])


# ---------------------------------------------------------------- providers

def resolve(cfg):
    """Fill in provider defaults for a tts config dict."""
    cfg = dict(cfg or {})
    provider = cfg.get("provider") or "google"
    if provider not in PROVIDER_DEFAULTS:
        raise ValueError(f"unknown TTS provider {provider!r}; choose one of {sorted(PROVIDER_DEFAULTS)}")
    out = dict(PROVIDER_DEFAULTS[provider])
    out.update({k: v for k, v in cfg.items() if v not in (None, "")})
    out["provider"] = provider
    return out


def _synth_fn(cfg, env):
    p = cfg["provider"]
    key = env.get(KEY_ENV.get(p, ""), "") if p in KEY_ENV else None
    if p in KEY_ENV and not key:
        raise RuntimeError(f"{KEY_ENV[p]} is not set. Add it to the .env file in your AI Nuggets folder.")
    model, voice = cfg["model"], cfg["voice"]
    if p == "google":
        voice_name = voice
        lang = "-".join(voice_name.split("-")[:2]) if voice_name.count("-") >= 2 else "en-US"

        def fn(text):
            data = json.loads(_request(
                f"{GOOGLE_TTS}/text:synthesize",
                {"input": {"text": text}, "voice": {"languageCode": lang, "name": voice_name},
                 "audioConfig": {"audioEncoding": "MP3"}},
                {"X-Goog-Api-Key": key}))
            if not data.get("audioContent"):
                raise RuntimeError(f"Google response had no audio; keys={list(data)}")
            return base64.b64decode(data["audioContent"])
    elif p == "mistral":
        def fn(text):
            data = json.loads(_request(
                "https://api.mistral.ai/v1/audio/speech",
                {"model": model, "input": text, "voice_id": voice, "response_format": "mp3"},
                {"Authorization": f"Bearer {key}"}))
            b64 = data.get("audio_data") or data.get("data")
            if not b64:
                raise RuntimeError(f"Mistral response had no audio; keys={list(data)}")
            return base64.b64decode(b64)
    elif p == "elevenlabs":
        def fn(text):
            return _request(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=mp3_44100_128",
                {"text": text, "model_id": model},
                {"xi-api-key": key, "Accept": "audio/mpeg"})
    elif p == "openai":
        def fn(text):
            body = {"model": model, "input": text, "voice": voice, "response_format": "mp3"}
            if cfg.get("instructions"):
                body["instructions"] = cfg["instructions"]
            return _request("https://api.openai.com/v1/audio/speech", body,
                            {"Authorization": f"Bearer {key}"})
    else:  # local OpenAI-compatible server
        def fn(text):
            return _request(cfg["url"], {"model": model, "input": text, "voice": voice,
                                         "response_format": "mp3"}, timeout=600)
    return fn


def _synthesize_chunks(chunks, fn, label, log, billed=None):
    parts = []
    for i, chunk in enumerate(chunks):
        floor = len(chunk) / MAX_CHARS_PER_SECOND
        attempt, rate_hits, last_err = 0, 0, None
        while attempt < CHUNK_RETRIES + 1:
            attempt += 1
            try:
                audio = fn(chunk)
                if billed:
                    billed(len(chunk))  # providers bill every successful request, retries included
            except HTTPError as e:
                resp = e.response
                if resp is not None and resp.status_code == 429:
                    rate_hits += 1
                    if rate_hits > RATE_LIMIT_MAX_ATTEMPTS:
                        raise RuntimeError(f"{label}: chunk {i+1} still rate-limited after {rate_hits} tries") from e
                    try:
                        wait = int(resp.headers.get("Retry-After", RATE_LIMIT_DEFAULT_WAIT))
                    except (TypeError, ValueError):
                        wait = RATE_LIMIT_DEFAULT_WAIT
                    log(f"  [{label}] chunk {i+1}/{len(chunks)} rate-limited; waiting {wait}s")
                    time.sleep(wait)
                    attempt -= 1
                    continue
                if resp is not None and (resp.status_code in (401, 403) or "API_KEY_INVALID" in resp.text):
                    raise RuntimeError(f"the API key was rejected ({str(e)[:200]})") from e
                last_err = str(e)
                log(f"  [{label}] chunk {i+1}/{len(chunks)} attempt {attempt} error: {e}")
                continue
            except Exception as e:  # network errors etc.
                last_err = str(e)
                log(f"  [{label}] chunk {i+1}/{len(chunks)} attempt {attempt} error: {e}")
                continue
            dur = _bytes_duration(audio)
            if dur < floor:
                last_err = f"{dur:.1f}s of audio for {len(chunk)} chars (likely truncated)"
                log(f"  [{label}] chunk {i+1}/{len(chunks)} attempt {attempt}: {last_err}")
                continue
            log(f"  [{label}] chunk {i+1}/{len(chunks)} ({len(chunk)} chars) -> {dur:.1f}s")
            parts.append(audio)
            break
        else:
            raise RuntimeError(f"{label}: chunk {i+1} failed after retries: {last_err}")
    return parts


def synthesize(text, output, cfg, env, log=print, guard=None, record=None):
    """Synthesize `text` to `output` (mp3). Tries cfg, then cfg['fallback'].

    guard(cfg, n_chars) may raise to refuse a provider (e.g. a monthly limit);
    the fallback is then tried. record(cfg, n_chars) is called for every
    billed request.
    """
    attempts = [resolve(cfg)]
    if cfg.get("fallback"):
        attempts.append(resolve(cfg["fallback"]))
    errors = []
    for c in attempts:
        label = f"{c['provider']}:{c['voice']}"
        try:
            if guard:
                guard(c, len(text))
            chunks = chunk_text(text, int(c["chunk"]))
            log(f"Synthesizing {len(text)} chars in {len(chunks)} chunk(s) with {label}")
            billed = (lambda n, c=c: record(c, n)) if record else None
            parts = _synthesize_chunks(chunks, _synth_fn(c, env), label, log, billed)
            stitch(parts, output, speed=float(c.get("speed", 1.0)))
            return c["provider"]
        except Exception as e:
            errors.append(f"{label}: {e}")
            log(f"TTS with {label} failed: {e}")
    raise RuntimeError("; ".join(errors))


def check_key(provider, env):
    """Return (ok, message) after a cheap authenticated call."""
    if provider == "local":
        return True, "local server (no key needed; run a test clip to confirm it is up)"
    var = KEY_ENV[provider]
    key = env.get(var)
    if not key:
        return False, f"{var} is not set"
    url, headers = {
        "mistral": ("https://api.mistral.ai/v1/models", {"Authorization": f"Bearer {key}"}),
        "openai": ("https://api.openai.com/v1/models", {"Authorization": f"Bearer {key}"}),
        "elevenlabs": ("https://api.elevenlabs.io/v1/voices", {"xi-api-key": key}),
        "google": (f"{GOOGLE_TTS}/voices?languageCode=en-US", {"X-Goog-Api-Key": key}),
    }[provider]
    try:
        _request(url, headers=headers, timeout=30)
        return True, f"{var} accepted"
    except HTTPError as e:
        code = e.response.status_code if e.response is not None else "?"
        return False, f"{var} rejected (HTTP {code})"
    except Exception as e:
        return False, f"could not reach {provider}: {e}"


def list_voices(provider, env):
    if provider == "openai":
        return [(v, v) for v in OPENAI_VOICES]
    if provider == "elevenlabs":
        key = env.get("ELEVENLABS_API_KEY")
        if not key:
            raise RuntimeError("ELEVENLABS_API_KEY is not set")
        data = json.loads(_request("https://api.elevenlabs.io/v1/voices", headers={"xi-api-key": key}))
        out = []
        for v in data.get("voices", []):
            labels = v.get("labels") or {}
            desc = ", ".join(str(x) for x in (labels.get("gender"), labels.get("accent"), labels.get("age"),
                                               labels.get("description") or labels.get("descriptive")) if x)
            out.append((v.get("voice_id"), f"{v.get('name')}" + (f" ({desc})" if desc else "")))
        return out
    if provider == "google":
        key = env.get("GOOGLE_TTS_API_KEY")
        if not key:
            raise RuntimeError("GOOGLE_TTS_API_KEY is not set")
        data = json.loads(_request(f"{GOOGLE_TTS}/voices?languageCode=en-US", headers={"X-Goog-Api-Key": key}))
        voices = [v for v in data.get("voices", []) if "Chirp3-HD" in v.get("name", "")] or data.get("voices", [])
        return [(v["name"], v.get("ssmlGender", "").lower()) for v in voices]
    if provider == "mistral":
        return [("en_paul_neutral", "Paul, neutral (used by the original AI Nuggets shows); "
                 "more voices are listed in Mistral's console")]
    return [("af_heart", "Kokoro default; ask your server: GET <server>/v1/audio/voices")]


# Free characters per month, by billing pool, as of PRICES_AS_OF. Google
# counts each voice family separately; ElevenLabs' free plan is in credits
# (about one per character). Used as default limits by the usage guard.
FREE_ALLOWANCE = {
    "google:chirp3-hd": 1_000_000,
    "google:neural2": 1_000_000,
    "google:wavenet": 1_000_000,
    "google:standard": 4_000_000,
    "elevenlabs": 10_000,
}


def usage_pool(cfg):
    """The billing pool a resolved tts config draws from (None = not billed)."""
    p = cfg["provider"]
    if p == "local":
        return None
    if p == "google":
        v = cfg.get("voice", "").lower()
        for family in ("chirp3-hd", "neural2", "wavenet", "standard", "studio"):
            if family in v:
                return f"google:{family}"
        return "google:other"
    return p


def monthly_chars(minutes, per_week, chars_per_minute=1000):
    """Characters of script per month for episodes of `minutes` length."""
    return minutes * chars_per_minute * per_week * 52 / 12


def cost_table(minutes, per_week):
    chars = monthly_chars(minutes, per_week)
    rows = []
    for provider, tier, per_m, free, note in PRICES:
        if free is None:
            cost = 0.0
        else:
            cost = max(0.0, chars - free) * per_m / 1_000_000
        rows.append((provider, tier, cost, note))
    return chars, rows
