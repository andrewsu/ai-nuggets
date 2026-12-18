#!/usr/bin/env python3
"""AI Nuggets: run your own literature podcast on your own accounts.

This is the command-line half of the AI Nuggets Claude Code plugin. Claude
(through the plugin's skills) does the reading and writing; this tool does
the mechanical parts: workspace setup, text-to-speech, uploading to
Cloudflare R2 and keeping each show's RSS feed up to date.

Stdlib only; Python 3.8+. Needs ffmpeg/ffprobe for audio and Node's `npx`
(for Cloudflare's `wrangler`) for publishing.

Workspace: $AI_NUGGETS_HOME, default ~/nuggets.

Commands (run with -h for details):
  init                    create the workspace (safe to re-run)
  doctor [--online]       check that everything is set up
  config get|set          read or change config.json values
  new-show SLUG ...       create a show
  list-shows              list shows and their feed URLs
  voices [--provider P]   list voices for a TTS provider
  tts-costs               estimate monthly TTS cost for each provider
  usage                   this month's TTS usage; warn/stop near a limit
  tts-sample              synthesize a short test clip
  tts SHOW SCRIPT         synthesize an episode script to mp3
  check-links SCRIPT      verify the links in an episode script
  publish SHOW SCRIPT     upload the mp3 and update the feed
  produce SHOW SCRIPT     check-links + tts + publish in one step
  render-feed SHOW        rebuild (and optionally upload) feed.xml
  shipped SHOW            list past episodes (to avoid repeats)
  upload-test             check that R2 uploads are publicly reachable
  schedule --time HH:MM   write the daily runner and scheduler entry
"""
from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import json
import os
import platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from xml.dom import minidom
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tts  # noqa: E402

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = PLUGIN_ROOT / "templates"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$")
BASENAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-[a-z0-9][a-z0-9-]*$")

DEFAULT_CONFIG = {
    "publish": {
        "backend": "r2",          # "r2", or "local" to skip uploading (testing)
        "bucket": "",
        "public_base_url": "",    # e.g. https://pub-xxxx.r2.dev, no trailing slash
    },
    "tts": {"provider": "google"},
    "author": "",
    "timezone_note": "",
    # Monthly text-to-speech usage guard (usage is always recorded in
    # usage.json; this only decides whether to warn or stop).
    "usage_guard": {"enabled": False, "action": "stop", "warn_at": 0.8, "limits": {}},
}

ENV_TEMPLATE = """\
# AI Nuggets secrets. Keep this file private (it is chmod 600).
# Paste each key after the = sign. Do not paste keys into a chat.

# Text-to-speech: fill in the one(s) you use. Google is the default.
GOOGLE_TTS_API_KEY=
MISTRAL_API_KEY=
ELEVENLABS_API_KEY=
OPENAI_API_KEY=

# Optional: a Cloudflare API token with R2 edit permission. Leave empty if
# you used `npx wrangler login`; set it if scheduled runs can't upload.
CLOUDFLARE_API_TOKEN=
CLOUDFLARE_ACCOUNT_ID=

# Optional: long-lived Claude login for scheduled runs, from `claude setup-token`.
CLAUDE_CODE_OAUTH_TOKEN=
"""

WORKSPACE_SETTINGS = {
    "permissions": {
        "allow": [
            "WebSearch",
            "WebFetch",
            "Read",
            "Edit(shows/**)",
            "Write(shows/**)",
            "Write(.scratch/**)",
            "Bash(python3:*)",
            "Bash(curl:*)",
            "Bash(mkdir:*)",
            "Bash(ls:*)",
            "Bash(date:*)",
            "Bash(sleep:*)",
            "Bash(head:*)",
            "Bash(grep:*)",
            "Bash(wc:*)",
        ]
    }
}

WORKSPACE_CLAUDE_MD = """\
# AI Nuggets workspace

This folder holds your AI Nuggets podcasts. It is managed by the
`ai-nuggets` Claude Code plugin.

- `shows/<slug>/PROMPT.md` describes each show: audience, topics, sources,
  format. Edit it freely, or ask Claude ("make my show less about X").
- `shows/<slug>/notes.md` is where feedback and running notes accumulate.
- `config.json` holds non-secret settings; `.env` holds API keys.

To make an episode: ask Claude to "make today's episode of <show>", or run
the `/ai-nuggets:make-episode` skill. Put temporary files in `.scratch/`.
"""


# ------------------------------------------------------------------ basics

def die(msg, code=1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def home() -> Path:
    return Path(os.environ.get("AI_NUGGETS_HOME", "~/nuggets")).expanduser()


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def load_config():
    cfg = read_json(home() / "config.json")
    if cfg is None:
        die(f"No workspace at {home()}. Run `nuggets.py init` first (or the /ai-nuggets:setup skill).")
    return cfg


def load_env():
    env = dict(os.environ)
    path = home() / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            if v and not env.get(k.strip()):
                env[k.strip()] = v
    return env


def show_dir(slug) -> Path:
    return home() / "shows" / slug


def load_show(slug):
    d = show_dir(slug)
    s = read_json(d / "show.json")
    if s is None:
        known = ", ".join(list_slugs()) or "none yet"
        die(f"No show '{slug}' (known shows: {known}).")
    return s


def list_slugs():
    root = home() / "shows"
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if (p / "show.json").exists())


def merged_tts(cfg, show):
    out = dict(cfg.get("tts") or {})
    show_tts = dict(show.get("tts") or {})
    if show_tts.get("provider") and show_tts.get("provider") != out.get("provider"):
        out = {}  # a different provider: don't inherit another provider's voice/model
    out.update(show_tts)
    return out


def public_url(cfg, key):
    pub = cfg.get("publish", {})
    if pub.get("backend") == "local":
        return (home() / "public" / key).as_uri()
    base = (pub.get("public_base_url") or "").rstrip("/")
    if not base:
        die("publish.public_base_url is not set. Run the /ai-nuggets:setup skill (Cloudflare step).")
    return f"{base}/{key}"


def feed_key(show):
    return f"{show['feed_id']}/feed.xml"


def episode_key(show, basename):
    return f"{show['feed_id']}/episodes/{basename}.mp3"


# ------------------------------------------------------------------ uploading

def npx():
    exe = shutil.which("npx")
    if not exe:
        die("`npx` was not found. Install Node.js 18+ (https://nodejs.org) and try again.")
    return exe


def upload(cfg, local: Path, key: str, content_type: str, cache_control: str = None):
    pub = cfg.get("publish", {})
    if pub.get("backend") == "local":
        dest = home() / "public" / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(local, dest)
        return
    bucket = pub.get("bucket")
    if not bucket:
        die("publish.bucket is not set. Run the /ai-nuggets:setup skill (Cloudflare step).")
    cmd = [npx(), "--yes", "wrangler", "r2", "object", "put", f"{bucket}/{key}",
           "--file", str(local), "--content-type", content_type, "--remote"]
    if cache_control:
        cmd += ["--cache-control", cache_control]
    env = load_env()
    env.setdefault("WRANGLER_SEND_METRICS", "false")
    r = subprocess.run(cmd, cwd=str(home()), env=env, capture_output=True, text=True)
    if r.returncode != 0:
        tail = (r.stderr or r.stdout).strip()[-1500:]
        hint = ""
        if "auth" in tail.lower() or "login" in tail.lower() or "10000" in tail:
            hint = ("\nHint: run `npx wrangler login`, or put a CLOUDFLARE_API_TOKEN with R2 edit "
                    "permission in the .env file.")
        die(f"Upload of {key} to R2 failed:\n{tail}{hint}")


def http_status(url, method="HEAD"):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": "ai-nuggets-plugin"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:
        return f"error: {e}"


# ------------------------------------------------------------------ scripts

def parse_script(path: Path):
    """Parse an episode script.

    Format:
        ---
        title: One-line episode title
        summary: One or two sentences for podcast apps.
        link: https://primary-source.example/...
        ---

        ## Show notes
        Longer description with links (shown in the podcast app).

        ## Script
        The spoken text.
    """
    text = path.read_text()
    meta = {}
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            for line in text[3:end].strip().splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip().lower()] = v.strip()
            text = text[end + 4:]
    sections, current = {}, None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            current = m.group(1).strip().lower()
            sections[current] = []
        elif current:
            sections[current].append(line)
        elif not meta.get("title"):
            h = re.match(r"^#\s+(.+)$", line)
            if h:
                meta["title"] = h.group(1).strip()
    sections = {k: "\n".join(v).strip() for k, v in sections.items()}
    if "script" not in sections or not sections["script"]:
        die(f"{path} has no '## Script' section.")
    if not meta.get("title"):
        die(f"{path} has no title (add `title:` to the front matter).")
    links = re.findall(r"https?://[^\s)>\]\"']+", text)
    if meta.get("link"):
        links.insert(0, meta["link"])
    return {
        "title": meta["title"],
        "summary": meta.get("summary", ""),
        "link": meta.get("link", ""),
        "notes": sections.get("show notes") or sections.get("notes") or meta.get("summary", ""),
        "script": sections["script"],
        "links": list(dict.fromkeys(l.rstrip(".,;") for l in links)),
    }


def basename_of(script: Path):
    b = script.stem
    if not BASENAME_RE.match(b):
        die(f"Script file name must look like YYYY-MM-DD-short-slug.md (got {script.name}).")
    return b


def check_url(url):
    """Return (ok, detail). Only clear 'does not exist' answers count as failures."""
    m = re.search(r"(bio|med)rxiv\.org/content/(10\.\d+/[^\s?#]+?)(v\d+)?(\.full.*)?$", url)
    if m:
        server = "biorxiv" if m.group(1) == "bio" else "medrxiv"
        api = f"https://api.biorxiv.org/details/{server}/{m.group(2)}"
        try:
            with urllib.request.urlopen(urllib.request.Request(api, headers={"User-Agent": "ai-nuggets-plugin"}), timeout=30) as r:
                data = json.loads(r.read())
            if data.get("collection"):
                return True, "found in bioRxiv API"
            return False, "bioRxiv API has no record of this DOI (check the 10.1101 vs 10.64898 prefix)"
        except Exception as e:
            return True, f"could not verify ({e})"
    status = http_status(url, "GET")
    if status in (404, 410):
        return False, f"HTTP {status}"
    return True, f"HTTP {status}"


# ------------------------------------------------------------------ feed

def rfc2822(d: dt.datetime):
    return email.utils.format_datetime(d.astimezone(dt.timezone.utc))


def render_feed(cfg, slug, show):
    d = show_dir(slug)
    episodes = read_json(d / "episodes.json", [])
    episodes = sorted(episodes, key=lambda e: e["pub_date"], reverse=True)
    self_url = public_url(cfg, feed_key(show))
    author = show.get("author") or cfg.get("author") or "AI Nuggets"
    e = lambda s: escape(str(s or ""))  # noqa: E731
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" '
        'xmlns:atom="http://www.w3.org/2005/Atom">',
        "  <channel>",
        f"    <title>{e(show['title'])}</title>",
        f"    <link>{e(show.get('link') or self_url)}</link>",
        f"    <description>{e(show['description'])}</description>",
        f"    <language>{e(show.get('language', 'en-us'))}</language>",
        f"    <itunes:author>{e(author)}</itunes:author>",
        f"    <itunes:summary>{e(show['description'])}</itunes:summary>",
        f"    <itunes:category text=\"{e(show.get('category', 'Science'))}\"/>",
        f"    <itunes:explicit>{'true' if show.get('explicit') else 'false'}</itunes:explicit>",
        f'    <atom:link href="{e(self_url)}" rel="self" type="application/rss+xml"/>',
    ]
    if show.get("unlisted", True):
        out.append("    <itunes:block>Yes</itunes:block>")
    if show.get("image_key"):
        out.append(f'    <itunes:image href="{e(public_url(cfg, show["image_key"]))}"/>')
    for ep in episodes:
        out += [
            "    <item>",
            f"      <title>{e(ep['title'])}</title>",
            f"      <description>{e(ep.get('description'))}</description>",
            f"      <itunes:summary>{e(ep.get('summary') or ep.get('description'))}</itunes:summary>",
        ]
        if ep.get("link"):
            out.append(f"      <link>{e(ep['link'])}</link>")
        out += [
            f'      <guid isPermaLink="false">{e(ep["basename"])}</guid>',
            f"      <pubDate>{e(ep['pub_date_rfc'])}</pubDate>",
            f'      <enclosure url="{e(public_url(cfg, episode_key(show, ep["basename"])))}" '
            f'length="{int(ep["bytes"])}" type="audio/mpeg"/>',
            f"      <itunes:duration>{int(round(ep['duration']))}</itunes:duration>",
            "      <itunes:explicit>false</itunes:explicit>",
            "    </item>",
        ]
    out += ["  </channel>", "</rss>", ""]
    feed_xml = "\n".join(out)
    minidom.parseString(feed_xml.encode())  # raises if malformed
    (d / "feed.xml").write_text(feed_xml)
    return d / "feed.xml"


# ------------------------------------------------------------------ commands

def cmd_init(a):
    h = home()
    created = []
    for sub in ("shows", "logs", ".scratch", ".claude"):
        p = h / sub
        if not p.exists():
            p.mkdir(parents=True)
            created.append(str(p))
    cfg_path = h / "config.json"
    if not cfg_path.exists():
        write_json(cfg_path, DEFAULT_CONFIG)
        created.append(str(cfg_path))
    env_path = h / ".env"
    if not env_path.exists():
        env_path.write_text(ENV_TEMPLATE)
        created.append(str(env_path))
    os.chmod(env_path, stat.S_IRUSR | stat.S_IWUSR)
    settings = h / ".claude" / "settings.json"
    if not settings.exists():
        data = json.loads(json.dumps(WORKSPACE_SETTINGS))
        # Unattended runs read the skills' reference files and run the
        # plugin's scripts from wherever Claude Code installed the plugin.
        dirs = [str(Path.home() / ".claude" / "plugins")]
        if not str(PLUGIN_ROOT).startswith(dirs[0]):
            dirs.append(str(PLUGIN_ROOT))
        data["permissions"]["additionalDirectories"] = dirs
        write_json(settings, data)
        created.append(str(settings))
    for name, body in ((".gitignore", ".env\n.scratch/\nlogs/\npublic/\nshows/*/episodes/\n"),
                       ("CLAUDE.md", WORKSPACE_CLAUDE_MD)):
        p = h / name
        if not p.exists():
            p.write_text(body)
            created.append(str(p))
    print(f"Workspace: {h}")
    print("Created:\n  " + "\n  ".join(created) if created else "Already set up; nothing changed.")
    print(f"Secrets file: {env_path} (private)")


def _check(ok, label, detail=""):
    mark = {True: "OK  ", False: "FAIL", None: "WARN"}[ok]
    print(f"[{mark}] {label}" + (f" — {detail}" if detail else ""))
    return ok


def cmd_doctor(a):
    results = []
    v = sys.version_info
    results.append(_check(v >= (3, 8), "Python", f"{v.major}.{v.minor}"))
    for tool, why in (("ffmpeg", "audio stitching"), ("ffprobe", "audio duration")):
        results.append(_check(bool(shutil.which(tool)), tool, why if shutil.which(tool) else
                              "missing: macOS `brew install ffmpeg`; Ubuntu `sudo apt install ffmpeg`"))
    results.append(_check(bool(shutil.which("npx")), "Node.js / npx", "needed for Cloudflare uploads"
                          if shutil.which("npx") else "missing: install Node.js 18+ from nodejs.org"))
    results.append(_check(bool(shutil.which("claude")) or None, "claude CLI on PATH",
                          "" if shutil.which("claude") else "needed only for scheduled runs"))
    h = home()
    cfg = read_json(h / "config.json")
    if cfg is None:
        _check(False, "Workspace", f"{h} not initialized; run `init`")
        sys.exit(1)
    results.append(_check(True, "Workspace", str(h)))
    env = load_env()
    t = tts.resolve(cfg.get("tts"))
    providers = {t["provider"]}
    for slug in list_slugs():
        providers.add(tts.resolve(merged_tts(cfg, load_show(slug)))["provider"])
    for p in sorted(providers):
        if a.online:
            ok, msg = tts.check_key(p, env)
        else:
            var = tts.KEY_ENV.get(p)
            ok = True if not var else bool(env.get(var))
            msg = "local server" if not var else (f"{var} present" if ok else f"{var} missing from .env")
        results.append(_check(ok, f"TTS provider {p}", msg))
        if p == "openai":
            _check(None, "OpenAI speech models",
                   f"OpenAI has announced they shut down on {tts.OPENAI_SHUTDOWN}; switch providers "
                   "(see `tts-costs` and the setup skill)")
    pub = cfg.get("publish", {})
    if pub.get("backend") == "local":
        results.append(_check(None, "Publishing", "backend=local (files go to ./public, not the internet)"))
    else:
        results.append(_check(bool(pub.get("bucket")), "R2 bucket", pub.get("bucket") or "not set"))
        results.append(_check(bool(pub.get("public_base_url")), "Public URL", pub.get("public_base_url") or "not set"))
        if a.online and shutil.which("npx"):
            r = subprocess.run([npx(), "--yes", "wrangler", "whoami"], cwd=str(h), env=load_env(),
                               capture_output=True, text=True)
            out = r.stdout + r.stderr
            ok = r.returncode == 0 and "not authenticated" not in out.lower()
            results.append(_check(ok, "Cloudflare login (wrangler)", "logged in" if ok else
                                  "run `npx wrangler login` or set CLOUDFLARE_API_TOKEN in .env"))
    for slug in list_slugs():
        show = load_show(slug)
        n = len(read_json(show_dir(slug) / "episodes.json", []))
        detail = f"{n} episode(s)"
        ok = True
        if a.online and n and pub.get("backend") != "local" and pub.get("public_base_url"):
            status = http_status(public_url(cfg, feed_key(show)))
            ok = status == 200
            detail += f"; feed URL returns {status}"
        results.append(_check(ok, f"Show {slug}", detail))
    if env.get("CLAUDE_CODE_OAUTH_TOKEN"):
        _check(True, "Claude login for scheduled runs", "long-lived token in .env")
    else:
        cred = Path.home() / ".claude" / ".credentials.json"
        data = read_json(cred) if cred.exists() else None
        exp = ((data or {}).get("claudeAiOauth") or {}).get("refreshTokenExpiresAt")
        if exp:
            days = (exp / 1000 - dt.datetime.now().timestamp()) / 86400
            _check(days > 5 or None, "Claude login for scheduled runs",
                   f"{days:.0f} days left; run `claude setup-token` for a long-lived token")
        else:
            _check(None, "Claude login for scheduled runs",
                   "not checked; for scheduled runs add a `claude setup-token` token to .env")
    g = cfg.get("usage_guard") or {}
    for pool, used in sorted((read_json(usage_path(), {}).get(month_key(), {})).items()):
        limit = pool_limit(cfg, pool)
        if limit:
            frac = used / limit
            ok = True if frac < float(g.get("warn_at", 0.8)) else (None if frac <= 1 else False)
            guard_note = "" if g.get("enabled") else "; guard off (`nuggets.py usage --enable`)"
            _check(ok, f"TTS usage {pool}", f"{used:,} of {limit:,} characters this month ({frac:.0%}){guard_note}")
    failed = [r for r in results if r is False]
    print(f"\n{len(failed)} problem(s) found." if failed else "\nAll required checks passed.")
    sys.exit(1 if failed else 0)


def _dig(d, dotted, create=False):
    parts = dotted.split(".")
    for p in parts[:-1]:
        if p not in d:
            if not create:
                raise KeyError(dotted)
            d[p] = {}
        d = d[p]
    return d, parts[-1]


def cmd_config(a):
    path = home() / "config.json"
    cfg = load_config()
    if a.action == "get":
        if not a.key:
            print(json.dumps(cfg, indent=2))
            return
        try:
            parent, last = _dig(cfg, a.key)
            print(json.dumps(parent[last], indent=2) if isinstance(parent[last], (dict, list)) else parent[last])
        except KeyError:
            die(f"{a.key} is not set")
    else:
        if a.value is None:
            die("config set needs KEY and VALUE")
        try:
            value = json.loads(a.value)
        except json.JSONDecodeError:
            value = a.value
        parent, last = _dig(cfg, a.key, create=True)
        parent[last] = value
        write_json(path, cfg)
        print(f"{a.key} = {json.dumps(value)}")


def cmd_new_show(a):
    load_config()
    if not SLUG_RE.match(a.slug):
        die("Slug must be 3-50 characters of lowercase letters, digits and hyphens.")
    d = show_dir(a.slug)
    if (d / "show.json").exists():
        die(f"Show '{a.slug}' already exists at {d}.")
    for sub in ("scripts", "episodes"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    show = {
        "slug": a.slug,
        "title": a.title,
        "description": a.description,
        "author": a.author or "",
        "language": a.language,
        "category": a.category,
        "explicit": False,
        "unlisted": True,
        "feed_id": f"{a.slug}-{secrets.token_hex(6)}",
        "tts": {},
        "pronunciations": {},
        "created": dt.date.today().isoformat(),
    }
    write_json(d / "show.json", show)
    write_json(d / "episodes.json", [])
    prompt = d / "PROMPT.md"
    if not prompt.exists():
        tpl = (TEMPLATES / "PROMPT.template.md").read_text()
        prompt.write_text(tpl.replace("{{TITLE}}", a.title).replace("{{SLUG}}", a.slug)
                          .replace("{{DESCRIPTION}}", a.description))
    notes = d / "notes.md"
    if not notes.exists():
        notes.write_text(f"# Notes for {a.title}\n\nListener feedback and running notes. "
                         "Claude reads this before every episode.\n")
    print(f"Created show '{a.slug}' at {d}")
    print(f"Edit the show's brief: {prompt}")
    cfg = load_config()
    if cfg.get("publish", {}).get("public_base_url") or cfg.get("publish", {}).get("backend") == "local":
        print(f"Feed URL (live after the first episode): {public_url(cfg, feed_key(show))}")


def cmd_list_shows(a):
    cfg = load_config()
    slugs = list_slugs()
    if not slugs:
        print("No shows yet.")
        return
    for slug in slugs:
        show = load_show(slug)
        n = len(read_json(show_dir(slug) / "episodes.json", []))
        try:
            url = public_url(cfg, feed_key(show))
        except SystemExit:
            url = "(publishing not configured)"
        print(f"{slug}\t{show['title']}\t{n} episode(s)\t{url}")


def cmd_voices(a):
    cfg = load_config()
    provider = a.provider or tts.resolve(cfg.get("tts"))["provider"]
    for vid, desc in tts.list_voices(provider, load_env()):
        print(f"{vid}\t{desc}")


def cmd_tts_costs(a):
    chars, rows = tts.cost_table(a.minutes, a.per_week)
    print(f"Episodes: {a.minutes:g} min, {a.per_week:g} per week  ->  about {chars:,.0f} characters a month")
    print(f"(estimate: ~1,000 characters of script per spoken minute; prices as of {tts.PRICES_AS_OF},")
    print(" list prices in US dollars; check the provider's pricing page before relying on them)\n")
    for provider, tier, cost, note in rows:
        c = "free" if cost == 0 else f"${cost:,.2f}/mo"
        print(f"  {provider:<10} {tier:<42} {c:>11}" + (f"   {note}" if note else ""))


# ------------------------------------------------------------------ usage

USAGE_MARGIN = 1.1  # allow for retried chunks when projecting an episode's cost


def month_key():
    return dt.date.today().strftime("%Y-%m")


def usage_path():
    return home() / "usage.json"


def usage_this_month(pool):
    return int((read_json(usage_path(), {}).get(month_key(), {})).get(pool, 0))


def record_usage(c, n):
    pool = tts.usage_pool(c)
    if not pool:
        return
    data = read_json(usage_path(), {})
    month = data.setdefault(month_key(), {})
    month[pool] = int(month.get(pool, 0)) + int(n)
    write_json(usage_path(), data)


def pool_limit(cfg, pool):
    g = cfg.get("usage_guard") or {}
    return (g.get("limits") or {}).get(pool) or tts.FREE_ALLOWANCE.get(pool)


def make_guard(cfg):
    g = cfg.get("usage_guard") or {}

    def guard(c, n):
        if not g.get("enabled"):
            return
        pool = tts.usage_pool(c)
        limit = pool and pool_limit(cfg, pool)
        if not limit:
            return
        used = usage_this_month(pool)
        projected = used + int(n * USAGE_MARGIN)
        status = (f"{pool} this month: {used:,} of {limit:,} characters used ({used / limit:.0%}); "
                  f"this episode needs about {n:,}")
        if projected > limit:
            if g.get("action", "stop") == "stop":
                raise RuntimeError(
                    f"USAGE LIMIT: {status}. Not synthesizing, to stay within the limit. Options: wait for "
                    f"next month, raise the limit (`nuggets.py usage --limit {pool}=N`), switch provider, "
                    f"or turn the guard off (`nuggets.py usage --disable`).")
            print(f"USAGE WARNING: {status}; this will go past the limit and may be billed.")
        elif projected >= limit * float(g.get("warn_at", 0.8)):
            print(f"USAGE WARNING: {status}; nearing the limit.")

    return guard


def cmd_usage(a):
    cfg = load_config()
    g = cfg.setdefault("usage_guard", dict(DEFAULT_CONFIG["usage_guard"]))
    changed = False
    if a.enable or a.disable:
        g["enabled"] = bool(a.enable)
        changed = True
    if a.action:
        g["action"], changed = a.action, True
    if a.warn_at is not None:
        if not 0 < a.warn_at <= 1:
            die("--warn-at must be between 0 and 1 (e.g. 0.8)")
        g["warn_at"], changed = a.warn_at, True
    for item in a.limit or []:
        pool, _, num = item.partition("=")
        if not num.replace(",", "").replace("_", "").isdigit():
            die("--limit takes POOL=CHARACTERS, e.g. google:chirp3-hd=1000000")
        g.setdefault("limits", {})[pool] = int(num.replace(",", "").replace("_", ""))
        changed = True
    if changed:
        write_json(home() / "config.json", cfg)
    pools = {tts.usage_pool(tts.resolve(cfg.get("tts")))}
    for slug in list_slugs():
        pools.add(tts.usage_pool(tts.resolve(merged_tts(cfg, load_show(slug)))))
    pools |= set(read_json(usage_path(), {}).get(month_key(), {}))
    pools.discard(None)
    state = "on" if g.get("enabled") else "off"
    print(f"Usage guard: {state}" + (f" (action: {g.get('action', 'stop')}, warn at "
                                      f"{float(g.get('warn_at', 0.8)):.0%})" if g.get("enabled") else ""))
    print(f"Month {month_key()} (counted from this workspace only):")
    for pool in sorted(pools):
        used, limit = usage_this_month(pool), pool_limit(cfg, pool)
        lim = f"{limit:,} ({used / limit:.0%})" if limit else "no limit set"
        print(f"  {pool:<20} {used:>11,} characters used   limit {lim}")


def _tts_cfg_from_args(base, a):
    c = dict(base)
    if a.provider and a.provider != c.get("provider"):
        c = {"provider": a.provider}
    for k in ("model", "voice", "speed", "url"):
        if getattr(a, k, None) is not None:
            c[k] = getattr(a, k)
    c.pop("fallback", None)
    return c


def cmd_tts_sample(a):
    cfg = load_config()
    base = merged_tts(cfg, load_show(a.show)) if a.show else (cfg.get("tts") or {})
    c = _tts_cfg_from_args(base, a)
    out = Path(a.out or (home() / ".scratch" / "sample.mp3")).expanduser()
    text = a.text or ("Hi, this is a test of your AI Nuggets voice. If this sounds right, "
                      "we're ready to make your first episode.")
    used = tts.synthesize(text, str(out), c, load_env(), guard=make_guard(cfg), record=record_usage)
    print(f"Wrote {out} ({tts.duration_seconds(str(out)):.1f}s, provider {used})")


def do_tts(cfg, slug, show, script: Path, out: Path = None):
    ep = parse_script(script)
    out = out or show_dir(slug) / "episodes" / f"{basename_of(script)}.mp3"
    text = tts.spoken_text(ep["script"], show.get("pronunciations"))
    words = len(text.split())
    print(f"Spoken text: {words} words (~{words / 150:.1f} min at a typical pace)")
    used = tts.synthesize(text, str(out), merged_tts(cfg, show), load_env(),
                          guard=make_guard(cfg), record=record_usage)
    print(f"Wrote {out} ({out.stat().st_size:,} bytes, {tts.duration_seconds(str(out)):.0f}s, provider {used})")
    return out


def cmd_tts(a):
    cfg = load_config()
    show = load_show(a.show)
    do_tts(cfg, a.show, show, Path(a.script).expanduser(), Path(a.out).expanduser() if a.out else None)


def do_check_links(script: Path):
    ep = parse_script(script)
    bad = []
    for url in ep["links"]:
        ok, detail = check_url(url)
        print(f"[{'OK  ' if ok else 'FAIL'}] {url} — {detail}")
        if not ok:
            bad.append(url)
    if not ep["links"]:
        print("[WARN] no links found; every episode should link its primary source")
    return bad


def cmd_check_links(a):
    bad = do_check_links(Path(a.script).expanduser())
    sys.exit(1 if bad else 0)


def do_publish(cfg, slug, show, script: Path, mp3: Path = None):
    ep = parse_script(script)
    basename = basename_of(script)
    mp3 = mp3 or show_dir(slug) / "episodes" / f"{basename}.mp3"
    if not mp3.exists():
        die(f"{mp3} not found. Run `tts` first.")
    duration = tts.duration_seconds(str(mp3))
    if duration < 20:
        die(f"{mp3} is only {duration:.0f}s long; refusing to publish what looks like a broken file.")
    date = dt.date.fromisoformat(BASENAME_RE.match(basename).group(1))
    now = dt.datetime.now(dt.timezone.utc)
    pub = now if date == now.date() else dt.datetime(date.year, date.month, date.day, 12, tzinfo=dt.timezone.utc)
    print(f"Uploading {mp3.name} ...")
    upload(cfg, mp3, episode_key(show, basename), "audio/mpeg", "public, max-age=31536000")
    episodes_path = show_dir(slug) / "episodes.json"
    episodes = [e for e in read_json(episodes_path, []) if e["basename"] != basename]
    try:
        script_ref = str(script.resolve().relative_to(show_dir(slug).resolve()))
    except ValueError:
        script_ref = str(script)
    episodes.append({
        "basename": basename,
        "title": ep["title"],
        "summary": ep["summary"],
        "description": ep["notes"],
        "link": ep["link"],
        "links": ep["links"],
        "pub_date": pub.isoformat(),
        "pub_date_rfc": rfc2822(pub),
        "bytes": mp3.stat().st_size,
        "duration": duration,
        "script": script_ref,
    })
    write_json(episodes_path, episodes)
    feed = render_feed(cfg, slug, show)
    upload(cfg, feed, feed_key(show), "application/rss+xml; charset=utf-8", "public, max-age=300")
    url = public_url(cfg, feed_key(show))
    print(f"Published '{ep['title']}' ({duration:.0f}s).")
    print(f"Feed: {url}")
    return url


def cmd_publish(a):
    cfg = load_config()
    show = load_show(a.show)
    do_publish(cfg, a.show, show, Path(a.script).expanduser(), Path(a.mp3).expanduser() if a.mp3 else None)


def cmd_produce(a):
    cfg = load_config()
    show = load_show(a.show)
    script = Path(a.script).expanduser()
    parse_script(script)
    basename_of(script)
    if not a.skip_link_check:
        bad = do_check_links(script)
        if bad:
            die("Fix or remove the broken link(s) above, then run produce again "
                "(or pass --skip-link-check if you are sure they are right).")
    mp3 = do_tts(cfg, a.show, show, script)
    do_publish(cfg, a.show, show, script, mp3)


def cmd_render_feed(a):
    cfg = load_config()
    show = load_show(a.show)
    feed = render_feed(cfg, a.show, show)
    print(f"Wrote {feed}")
    if a.upload:
        upload(cfg, feed, feed_key(show), "application/rss+xml; charset=utf-8", "public, max-age=300")
        print(f"Uploaded: {public_url(cfg, feed_key(show))}")


def cmd_shipped(a):
    load_config()
    load_show(a.show)
    eps = sorted(read_json(show_dir(a.show) / "episodes.json", []), key=lambda e: e["pub_date"], reverse=True)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=a.days)
    for e in eps:
        if dt.datetime.fromisoformat(e["pub_date"]) < cutoff:
            break
        print(f"{e['pub_date'][:10]}\t{e['title']}\t{' '.join(e.get('links') or [e.get('link', '')])}")


def cmd_upload_test(a):
    cfg = load_config()
    probe = home() / ".scratch" / "upload-test.txt"
    probe.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_hex(4)
    probe.write_text(f"ai-nuggets upload test {token}\n")
    key = f"_setup-check/{token}.txt"
    upload(cfg, probe, key, "text/plain")
    url = public_url(cfg, key)
    if cfg["publish"].get("backend") == "local":
        print(f"Local backend: wrote {url}")
        return
    status = http_status(url, "GET")
    if status == 200:
        print(f"OK: uploaded and fetched {url}")
    else:
        die(f"Uploaded, but {url} returned {status}. Is public access (r2.dev URL or custom domain) "
            "enabled on the bucket, and is publish.public_base_url right?")


RUNNER = """\
#!/bin/bash
# Daily AI Nuggets run. Written by `nuggets.py schedule`; safe to edit.
#
# The scheduler may start this script many times (at the scheduled time, at
# boot, at login, after wake). It makes at most one attempt per show per day,
# and only once the scheduled time has passed, so a computer that was off at
# that time gets exactly one catch-up run when it comes back.
#   --force   ignore the time-of-day and once-per-day checks
set -u
export AI_NUGGETS_HOME={home}
export PATH="{path}"
SCHEDULE_TIME="{hhmm}"   # HHMM, local time
SHOWS="{shows}"
CLAUDE="{claude}"
cd "$AI_NUGGETS_HOME" || exit 1
mkdir -p logs/state
log="logs/$(date +%F).log"
today=$(date +%F)
force=0; [ "${{1:-}}" = "--force" ] && force=1

if [ "$force" = 0 ] && [ "$(date +%H%M)" -lt "$SCHEDULE_TIME" ]; then
  exit 0   # too early today; a later trigger will run it
fi

# Collect the shows still due today before doing anything slow.
due=""
for show in $SHOWS; do
  [ -d "shows/$show" ] || continue
  if [ "$force" = 0 ]; then
    [ "$(cat "logs/state/$show.attempted" 2>/dev/null)" = "$today" ] && continue
  fi
  # Never make a second episode for a day that already has one.
  grep -q "\\"basename\\": \\"$today-" "shows/$show/episodes.json" 2>/dev/null && continue
  due="$due $show"
done
[ -z "$due" ] && exit 0

# One run at a time (a catch-up and a manual run could overlap).
lock="logs/state/run.lock"
if ! mkdir "$lock" 2>/dev/null; then
  if [ -n "$(find "$lock" -maxdepth 0 -mmin +360 2>/dev/null)" ]; then
    rmdir "$lock" 2>/dev/null; mkdir "$lock" 2>/dev/null || exit 0
  else
    echo "$(date) another run is in progress; exiting" >> "$log"; exit 0
  fi
fi
trap 'rmdir "$lock" 2>/dev/null' EXIT

set -a; [ -f .env ] && . ./.env; set +a
# An empty CLAUDE_CODE_OAUTH_TOKEN would override the normal login.
[ -z "${{CLAUDE_CODE_OAUTH_TOKEN:-}}" ] && unset CLAUDE_CODE_OAUTH_TOKEN

# After boot or wake the network may take a minute to come up.
for i in $(seq 1 30); do
  curl -s -o /dev/null --max-time 10 https://api.anthropic.com && break
  [ "$i" = 30 ] && {{ echo "$(date) no network after 5 minutes; will retry at the next trigger" >> "$log"; exit 1; }}
  sleep 10
done

run_limit=""
command -v timeout >/dev/null && run_limit="timeout 7200"
for show in $due; do
  echo "$today" > "logs/state/$show.attempted"
  echo "=== $show start $(date) ===" >> "$log"
  $run_limit "$CLAUDE" -p "Use the ai-nuggets make-episode skill to produce today's episode of the show '$show'. \\
This is an unattended scheduled run: do not ask questions; make reasonable choices and finish. \\
If an episode for today already exists, stop without making another." \\
    >> "$log" 2>&1
  echo "=== $show done (exit $?) $(date) ===" >> "$log"
done
"""

SYSTEMD_SERVICE = """\
[Unit]
Description=AI Nuggets daily podcast episodes

[Service]
Type=oneshot
ExecStart={runner}
"""

SYSTEMD_TIMER = """\
[Unit]
Description=AI Nuggets daily podcast episodes

[Timer]
OnCalendar=*-*-* {hh:02d}:{mm:02d}:00
# Run once at the next boot or wake if the scheduled time was missed.
Persistent=true

[Install]
WantedBy=timers.target
"""

LAUNCHD_LABEL = "org.ai-nuggets.daily"


def _systemd_user_available():
    if not shutil.which("systemctl") or not Path("/run/systemd/system").exists():
        return False
    r = subprocess.run(["systemctl", "--user", "is-system-running"], capture_output=True, text=True)
    return r.stdout.strip() not in ("", "offline") or r.returncode == 0


def cmd_schedule(a):
    load_config()
    m = re.match(r"^([01]?\d|2[0-3]):([0-5]\d)$", a.time)
    if not m:
        die("--time must look like 05:30 (24-hour, local time)")
    hour, minute = int(m.group(1)), int(m.group(2))
    shows = a.shows or list_slugs()
    if not shows:
        die("No shows to schedule yet.")
    claude = shutil.which("claude") or str(Path.home() / ".local/bin/claude")
    h = home()
    runner = h / "run-daily.sh"
    runner.write_text(RUNNER.format(home=h, path=os.environ.get("PATH", "/usr/bin:/bin"),
                                    hhmm=f"{hour:02d}{minute:02d}", shows=" ".join(shows), claude=claude))
    runner.chmod(0o755)
    print(f"Wrote {runner}")
    sched_dir = h / "scheduler"
    sched_dir.mkdir(exist_ok=True)

    scheduler = a.scheduler
    if scheduler == "auto":
        if platform.system() == "Darwin":
            scheduler = "launchd"
        elif _systemd_user_available():
            scheduler = "systemd"
        else:
            scheduler = "cron"
    print(f"Scheduler: {scheduler}")

    if scheduler == "launchd":
        plist = sched_dir / f"{LAUNCHD_LABEL}.plist"
        plist.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{LAUNCHD_LABEL}</string>
  <key>ProgramArguments</key><array><string>{runner}</string></array>
  <key>StartCalendarInterval</key><dict>
    <key>Hour</key><integer>{hour}</integer><key>Minute</key><integer>{minute}</integer>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>{h}/logs/launchd.log</string>
  <key>StandardErrorPath</key><string>{h}/logs/launchd.log</string>
</dict></plist>
""")
        print(f"Wrote {plist}")
        print("Runs at the scheduled time; after a missed time it runs once at the next wake or login.")
        print("To install:")
        print(f"  mkdir -p ~/Library/LaunchAgents && cp '{plist}' ~/Library/LaunchAgents/")
        print(f"  launchctl unload ~/Library/LaunchAgents/{LAUNCHD_LABEL}.plist 2>/dev/null; "
              f"launchctl load ~/Library/LaunchAgents/{LAUNCHD_LABEL}.plist")
        print("To remove:")
        print(f"  launchctl unload ~/Library/LaunchAgents/{LAUNCHD_LABEL}.plist && "
              f"rm ~/Library/LaunchAgents/{LAUNCHD_LABEL}.plist")
    elif scheduler == "systemd":
        service = sched_dir / "ai-nuggets.service"
        timer = sched_dir / "ai-nuggets.timer"
        service.write_text(SYSTEMD_SERVICE.format(runner=runner))
        timer.write_text(SYSTEMD_TIMER.format(hh=hour, mm=minute))
        print(f"Wrote {service}\nWrote {timer}")
        print("Runs at the scheduled time; after a missed time it runs once at the next boot or wake.")
        print("To install:")
        print(f"  mkdir -p ~/.config/systemd/user && cp '{service}' '{timer}' ~/.config/systemd/user/")
        print("  systemctl --user daemon-reload && systemctl --user enable --now ai-nuggets.timer")
        print("Optional, so it also runs when you are not logged in (always-on machines):")
        print("  loginctl enable-linger \"$USER\"")
        print("Check:  systemctl --user list-timers ai-nuggets.timer")
        print("To remove:")
        print("  systemctl --user disable --now ai-nuggets.timer && "
              "rm ~/.config/systemd/user/ai-nuggets.service ~/.config/systemd/user/ai-nuggets.timer")
    else:
        lines = [f"@reboot sleep 120 && {runner}", f"*/30 * * * * {runner}"]
        print("Cron starts the runner at boot and every 30 minutes; the runner itself makes")
        print("at most one attempt per show per day, after the scheduled time.")
        print("To install (keeps your other crontab entries):")
        body = "\\n".join(lines)
        print(f"  (crontab -l 2>/dev/null | grep -v '{runner}'; printf '{body}\\n') | crontab -")
        print("To remove:")
        print(f"  crontab -l | grep -v '{runner}' | crontab -")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create the workspace").set_defaults(fn=cmd_init)
    p = sub.add_parser("doctor", help="check setup")
    p.add_argument("--online", action="store_true", help="also test API keys, Cloudflare login and feed URLs")
    p.set_defaults(fn=cmd_doctor)

    p = sub.add_parser("config", help="get or set config.json values (dotted keys)")
    p.add_argument("action", choices=["get", "set"])
    p.add_argument("key", nargs="?")
    p.add_argument("value", nargs="?")
    p.set_defaults(fn=cmd_config)

    p = sub.add_parser("new-show", help="create a show")
    p.add_argument("slug")
    p.add_argument("--title", required=True)
    p.add_argument("--description", required=True)
    p.add_argument("--author", default="")
    p.add_argument("--language", default="en-us")
    p.add_argument("--category", default="Science")
    p.set_defaults(fn=cmd_new_show)

    sub.add_parser("list-shows").set_defaults(fn=cmd_list_shows)

    p = sub.add_parser("voices")
    p.add_argument("--provider", choices=sorted(tts.PROVIDER_DEFAULTS))
    p.set_defaults(fn=cmd_voices)

    p = sub.add_parser("usage", help="show this month's TTS usage; set the warn/stop guard")
    p.add_argument("--enable", action="store_true", help="turn the monthly limit guard on")
    p.add_argument("--disable", action="store_true", help="turn it off (usage is still recorded)")
    p.add_argument("--action", choices=["stop", "warn"], help="at the limit: stop synthesizing, or only warn")
    p.add_argument("--warn-at", type=float, help="warn from this fraction of the limit (default 0.8)")
    p.add_argument("--limit", action="append", metavar="POOL=CHARS",
                   help="set a monthly limit, e.g. google:chirp3-hd=1000000 or mistral=300000")
    p.set_defaults(fn=cmd_usage)

    p = sub.add_parser("tts-costs", help="estimate monthly text-to-speech cost per provider")
    p.add_argument("--minutes", type=float, default=5, help="episode length in minutes")
    p.add_argument("--per-week", type=float, default=7, help="episodes per week")
    p.set_defaults(fn=cmd_tts_costs)

    p = sub.add_parser("tts-sample", help="synthesize a short test clip")
    p.add_argument("--show")
    p.add_argument("--provider", choices=sorted(tts.PROVIDER_DEFAULTS))
    p.add_argument("--model")
    p.add_argument("--voice")
    p.add_argument("--speed", type=float)
    p.add_argument("--url", help="for provider=local: the server's /v1/audio/speech URL")
    p.add_argument("--text")
    p.add_argument("--out")
    p.set_defaults(fn=cmd_tts_sample)

    p = sub.add_parser("tts")
    p.add_argument("show")
    p.add_argument("script")
    p.add_argument("--out")
    p.set_defaults(fn=cmd_tts)

    p = sub.add_parser("check-links")
    p.add_argument("script")
    p.set_defaults(fn=cmd_check_links)

    p = sub.add_parser("publish")
    p.add_argument("show")
    p.add_argument("script")
    p.add_argument("--mp3")
    p.set_defaults(fn=cmd_publish)

    p = sub.add_parser("produce", help="check links, synthesize and publish")
    p.add_argument("show")
    p.add_argument("script")
    p.add_argument("--skip-link-check", action="store_true")
    p.set_defaults(fn=cmd_produce)

    p = sub.add_parser("render-feed")
    p.add_argument("show")
    p.add_argument("--upload", action="store_true")
    p.set_defaults(fn=cmd_render_feed)

    p = sub.add_parser("shipped")
    p.add_argument("show")
    p.add_argument("--days", type=int, default=60)
    p.set_defaults(fn=cmd_shipped)

    sub.add_parser("upload-test").set_defaults(fn=cmd_upload_test)

    p = sub.add_parser("schedule")
    p.add_argument("--time", required=True, help="local time, 24-hour HH:MM")
    p.add_argument("--scheduler", choices=["auto", "systemd", "launchd", "cron"], default="auto",
                   help="default: launchd on macOS, a systemd user timer on Linux, cron otherwise")
    p.add_argument("--shows", nargs="*")
    p.set_defaults(fn=cmd_schedule)

    a = ap.parse_args()
    try:
        a.fn(a)
    except (RuntimeError, ValueError) as e:
        die(str(e))


if __name__ == "__main__":
    main()
