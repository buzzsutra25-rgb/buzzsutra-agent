"""Shared helpers: config, env, time, retries, logging."""
import os, time, json, functools, logging, datetime as dt
from zoneinfo import ZoneInfo
import yaml, requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
TZ = ZoneInfo(CFG["posting"]["timezone"])
WORK = os.path.join(ROOT, "work")
os.makedirs(WORK, exist_ok=True)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("buzzsutra")


def env(name, required=True, default=None):
    v = os.environ.get(name, default)
    if required and not v:
        raise RuntimeError(f"Missing secret/env var: {name} (see README)")
    return v


def now():
    return dt.datetime.now(TZ)


def today():
    return now().strftime("%Y-%m-%d")


def parse_ts(s):
    """Parse ISO timestamp stored in the sheet; naive values are treated as IST."""
    if not s:
        return None
    d = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=TZ)


def retry(times=4, wait=4, on=(requests.RequestException,)):
    def deco(fn):
        @functools.wraps(fn)
        def inner(*a, **k):
            for i in range(times):
                try:
                    return fn(*a, **k)
                except on as e:
                    if i == times - 1:
                        raise
                    log.warning("%s failed (%s), retry %d", fn.__name__, e, i + 1)
                    time.sleep(wait * (2 ** i))
        return inner
    return deco


def http(method, url, **kw):
    """requests wrapper that raises with the response body (APIs put the real reason there)."""
    kw.setdefault("timeout", 120)
    r = requests.request(method, url, **kw)
    if r.status_code >= 400:
        raise requests.HTTPError(f"{r.status_code} {url.split('?')[0]}: {r.text[:600]}", response=r)
    return r


def jdump(o):
    return json.dumps(o, ensure_ascii=False)


# ---------------- language profiles (config: channel.language) ----------------
LANGS = {
    "english": {
        "name": "English", "yt_lang": "en", "search_lang": "en",
        "voice": "en-IN-PrabhatNeural", "fallback_voice": "en_US-ryan",
        "vo_rule": '"vo": what the voice says, in simple spoken English (short sentences, no emojis, no symbols).',
        "cap_rule": '"cap": the SAME sentence (on-screen captions).',
        "copy": "COPY THIS", "prompt_title": "Use this prompt", "comment_hint": "👇 Full prompt in the comments",
        "before": "BEFORE", "after": "AFTER ✨", "chat": "AI Chat",
        "cta_example": '"The full prompt is in the comments. Copy it, and follow for a new AI hack every day."',
        "comment": "📋 Full prompt (copy & paste):\n\n{prompt}\n\nDid it work? Tell me in the comments 👇",
        "ig_hint": "Full prompt in the comments 👇",
    },
    "hinglish": {
        "name": "Hinglish (Roman script)", "yt_lang": "hi", "search_lang": "hi",
        "voice": "hi-IN-MadhurNeural", "fallback_voice": "hi_IN-rohan",
        "vo_rule": '"vo": what the voice says, Hinglish written in DEVANAGARI script (English tech words transliterated, e.g. चैटजीपीटी, रिज्यूमे). Short spoken sentences.',
        "cap_rule": '"cap": the SAME sentence in Roman Hinglish (on-screen captions).',
        "copy": "COPY KARO", "prompt_title": "Yeh prompt copy karo", "comment_hint": "👇 Poora prompt comment mein",
        "before": "BEFORE", "after": "AFTER ✨", "chat": "AI Chat",
        "cta_example": '"Poora prompt comment mein hai, copy karo aur follow karo"',
        "comment": "📋 Poora prompt (copy karo):\n\n{prompt}\n\nKaam aaya? Comment mein batao 👇",
        "ig_hint": "Full prompt comment mein 👇",
    },
}
LANG = LANGS[CFG["channel"].get("language", "english")]
