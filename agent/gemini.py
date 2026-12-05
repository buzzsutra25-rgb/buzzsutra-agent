"""Gemini REST client built for the free tier.
- Two model lists in config.yaml: "quality" (few calls: scripts, topic plan, report) and "bulk" (many calls).
- Picks real model IDs from the API's model list, so renamed/preview IDs still work.
- When a model's DAILY free quota is used up it moves to the next model at once (never sleeps for hours).
- Google Search grounding is off unless config.yaml turns it on (it isn't free for Gemini 3+ models)."""
import base64, json, re, time
import requests
from .common import CFG, env, log

BASE = "https://generativelanguage.googleapis.com/v1beta"
G = CFG["gemini"]
_available = {}      # resolved model ids (cached per run)
_exhausted = set()   # models whose daily quota is gone in this run


def search_enabled():
    return bool(G.get("search_grounding", False))


def _list_models():
    if "ids" not in _available:
        ids, token = [], None
        try:
            while True:
                r = requests.get(f"{BASE}/models", headers={"x-goog-api-key": env("GEMINI_API_KEY")},
                                 params={"pageSize": 1000, **({"pageToken": token} if token else {})}, timeout=30)
                r.raise_for_status()
                d = r.json()
                ids += [m["name"].split("/")[-1] for m in d.get("models", [])
                        if "generateContent" in m.get("supportedGenerationMethods", [])]
                token = d.get("nextPageToken")
                if not token:
                    break
        except Exception as e:
            log.warning("could not list Gemini models (%s); using config names as-is", str(e)[:120])
            ids = []
        _available["ids"] = ids
    return _available["ids"]


def resolve(tier):
    """Config preference names -> model ids this key can actually call, in preference order."""
    prefs = G.get(tier) or G.get("bulk") or []
    ids = _list_models()
    if not ids:
        return list(prefs)
    out = []
    for p in prefs:
        if p in ids:
            out.append(p)
        else:  # e.g. "gemini-3.5-flash-lite" -> "gemini-3.5-flash-lite-preview-11-2026"
            match = sorted(i for i in ids if i.startswith(p + "-"))
            if match:
                out.append(match[-1])
    return list(dict.fromkeys(out)) or list(prefs)


def _retry_seconds(text):
    m = re.search(r'"retryDelay":\s*"(\d+)s"', text)
    return int(m.group(1)) if m else None


def _call(parts, *, json_out=False, search=False, temperature=0.8, system=None, tier="bulk", timeout=150, tries=None):
    search = search and search_enabled()
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": {"temperature": temperature}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if search:  # Google Search grounding (cannot be combined with JSON mime type)
        body["tools"] = [{"google_search": {}}]
    elif json_out:
        body["generationConfig"]["responseMimeType"] = "application/json"
    tries = tries or G.get("max_retries", 6)
    models = [m for m in resolve(tier) if m not in _exhausted]
    overloaded, attempt, last = 0, 0, ""
    while attempt < tries:
        if not models:
            raise RuntimeError("All Gemini models are out of free quota for today (resets at midnight Pacific "
                               f"= 13:30 IST). Last error: {last[:200]}")
        model = models[0]
        try:
            r = requests.post(f"{BASE}/models/{model}:generateContent",
                              headers={"x-goog-api-key": env("GEMINI_API_KEY")}, json=body, timeout=timeout)
        except requests.Timeout:
            attempt += 1; last = f"timeout after {timeout}s"
            log.warning("Gemini %s timed out after %ss", model, timeout)
            continue
        last = f"{r.status_code} {r.text[:300]}"
        if r.status_code == 404:  # retired / not available for this key
            log.warning("Gemini model %s not available, trying next", model)
            _exhausted.add(model); models.pop(0)
            continue
        if r.status_code == 403 and len(models) > 1:  # refuses this request (e.g. video links) -> next model, this call only
            log.warning("Gemini model %s refused this request (403), trying %s", model, models[1])
            models.pop(0)
            continue
        if r.status_code == 429:
            wait = _retry_seconds(r.text)
            if wait is None or wait > 90 or "PerDay" in r.text:  # daily quota gone -> next model now
                log.warning("Gemini %s daily free quota used up, switching model", model)
                _exhausted.add(model); models.pop(0)
                continue
            attempt += 1
            log.warning("Gemini %s per-minute limit, waiting %ss", model, wait + 2)
            time.sleep(wait + 2)
            continue
        if r.status_code == 400 and "tools" in body and re.search(r"search|ground", r.text, re.I):
            log.warning("Google Search grounding not allowed, retrying without it")
            body.pop("tools")
            if json_out:
                body["generationConfig"]["responseMimeType"] = "application/json"
            continue
        if r.status_code in (500, 502, 503, 504):
            attempt += 1; overloaded += 1
            if overloaded >= 2 and len(models) > 1:  # overloaded -> rotate to the next model
                log.warning("Gemini %s overloaded, switching to %s", model, models[1])
                models.append(models.pop(0)); overloaded = 0
                continue
            log.warning("Gemini %s %s, waiting %ss", model, r.status_code, 15 * attempt)
            time.sleep(15 * attempt)
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"Gemini {model} {r.status_code}: {r.text[:500]}")
        data = r.json()
        try:
            out = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
            if out.strip():
                return out
        except (KeyError, IndexError):
            pass
        attempt += 1
        log.warning("Gemini %s returned an empty/blocked answer, retrying", model)
        time.sleep(3)
    raise RuntimeError(f"Gemini failed after {tries} attempts: {last[:300]}")


def parse_json(text):
    """Accept raw JSON or JSON inside ``` fences / surrounding prose."""
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        s = min([i for i in (t.find("{"), t.find("[")) if i >= 0], default=-1)
        e = max(t.rfind("}"), t.rfind("]"))
        if s >= 0 and e > s:
            return json.loads(t[s:e + 1])
        raise


def as_dict(x):
    """Models sometimes wrap a single object in a list."""
    if isinstance(x, list) and x and isinstance(x[0], dict):
        return x[0]
    return x if isinstance(x, dict) else {}


def text(prompt, tier="bulk", **kw):
    return _call([{"text": prompt}], tier=tier, **kw)


def ask_json(prompt, *, search=False, tier="bulk", **kw):
    use_search = search and search_enabled()
    out = _call([{"text": prompt}], json_out=not use_search, search=use_search, tier=tier, **kw)
    return parse_json(out)


def video_json(youtube_url, prompt):
    """Gemini watches a public YouTube video directly from its URL (short timeout, few retries)."""
    parts = [{"file_data": {"file_uri": youtube_url}}, {"text": prompt}]
    return as_dict(parse_json(_call(parts, json_out=True, temperature=0.3, tier="video", timeout=120, tries=4)))


def images_json(paths, prompt):
    parts = [{"inline_data": {"mime_type": "image/jpeg",
                              "data": base64.b64encode(open(p, "rb").read()).decode()}} for p in paths]
    parts.append({"text": prompt})
    return as_dict(parse_json(_call(parts, json_out=True, temperature=0.1, tier="bulk")))
"""Gemini REST client built for the free tier.
- Two model lists in config.yaml: "quality" (few calls: scripts, topic plan, report) and "bulk" (many calls).
- Picks real model IDs from the API's model list, so renamed/preview IDs still work.
- When a model's DAILY free quota is used up it moves to the next model at once (never sleeps for hours).
- Google Search grounding is off unless config.yaml turns it on (it isn't free for Gemini 3+ models)."""
import base64, json, re, time
import requests
from .common import CFG, env, log

BASE = "https://generativelanguage.googleapis.com/v1beta"
G = CFG["gemini"]
_available = {}      # resolved model ids (cached per run)
_exhausted = set()   # models whose daily quota is gone in this run


def search_enabled():
    return bool(G.get("search_grounding", False))


def _list_models():
    if "ids" not in _available:
        ids, token = [], None
        try:
            while True:
                r = requests.get(f"{BASE}/models", headers={"x-goog-api-key": env("GEMINI_API_KEY")},
                                 params={"pageSize": 1000, **({"pageToken": token} if token else {})}, timeout=30)
                r.raise_for_status()
                d = r.json()
                ids += [m["name"].split("/")[-1] for m in d.get("models", [])
                        if "generateContent" in m.get("supportedGenerationMethods", [])]
                token = d.get("nextPageToken")
                if not token:
                    break
        except Exception as e:
            log.warning("could not list Gemini models (%s); using config names as-is", str(e)[:120])
            ids = []
        _available["ids"] = ids
    return _available["ids"]


def resolve(tier):
    """Config preference names -> model ids this key can actually call, in preference order."""
    prefs = G.get(tier) or G.get("bulk") or []
    ids = _list_models()
    if not ids:
        return list(prefs)
    out = []
    for p in prefs:
        if p in ids:
            out.append(p)
        else:  # e.g. "gemini-3.5-flash-lite" -> "gemini-3.5-flash-lite-preview-11-2026"
            match = sorted(i for i in ids if i.startswith(p + "-"))
            if match:
                out.append(match[-1])
    return list(dict.fromkeys(out)) or list(prefs)


def _retry_seconds(text):
    m = re.search(r'"retryDelay":\s*"(\d+)s"', text)
    return int(m.group(1)) if m else None


def _call(parts, *, json_out=False, search=False, temperature=0.8, system=None, tier="bulk", timeout=150, tries=None):
    search = search and search_enabled()
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": {"temperature": temperature}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if search:  # Google Search grounding (cannot be combined with JSON mime type)
        body["tools"] = [{"google_search": {}}]
    elif json_out:
        body["generationConfig"]["responseMimeType"] = "application/json"
    tries = tries or G.get("max_retries", 6)
    models = [m for m in resolve(tier) if m not in _exhausted]
    overloaded, attempt, last = 0, 0, ""
    while attempt < tries:
        if not models:
            raise RuntimeError("All Gemini models are out of free quota for today (resets at midnight Pacific "
                               f"= 13:30 IST). Last error: {last[:200]}")
        model = models[0]
        try:
            r = requests.post(f"{BASE}/models/{model}:generateContent",
                              headers={"x-goog-api-key": env("GEMINI_API_KEY")}, json=body, timeout=timeout)
        except requests.Timeout:
            attempt += 1; last = f"timeout after {timeout}s"
            log.warning("Gemini %s timed out after %ss", model, timeout)
            continue
        last = f"{r.status_code} {r.text[:300]}"
        if r.status_code == 404:  # retired / not available for this key
            log.warning("Gemini model %s not available, trying next", model)
            _exhausted.add(model); models.pop(0)
            continue
        if r.status_code == 403 and len(models) > 1:  # refuses this request (e.g. video links) -> next model, this call only
            log.warning("Gemini model %s refused this request (403), trying %s", model, models[1])
            models.pop(0)
            continue
        if r.status_code == 429:
            wait = _retry_seconds(r.text)
            if wait is None or wait > 90 or "PerDay" in r.text:  # daily quota gone -> next model now
                log.warning("Gemini %s daily free quota used up, switching model", model)
                _exhausted.add(model); models.pop(0)
                continue
            attempt += 1
            log.warning("Gemini %s per-minute limit, waiting %ss", model, wait + 2)
            time.sleep(wait + 2)
            continue
        if r.status_code == 400 and "tools" in body and re.search(r"search|ground", r.text, re.I):
            log.warning("Google Search grounding not allowed, retrying without it")
            body.pop("tools")
            if json_out:
                body["generationConfig"]["responseMimeType"] = "application/json"
            continue
        if r.status_code in (500, 502, 503, 504):
            attempt += 1; overloaded += 1
            if overloaded >= 2 and len(models) > 1:  # overloaded -> rotate to the next model
                log.warning("Gemini %s overloaded, switching to %s", model, models[1])
                models.append(models.pop(0)); overloaded = 0
                continue
            log.warning("Gemini %s %s, waiting %ss", model, r.status_code, 15 * attempt)
            time.sleep(15 * attempt)
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"Gemini {model} {r.status_code}: {r.text[:500]}")
        data = r.json()
        try:
            out = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
            if out.strip():
                return out
        except (KeyError, IndexError):
            pass
        attempt += 1
        log.warning("Gemini %s returned an empty/blocked answer, retrying", model)
        time.sleep(3)
    raise RuntimeError(f"Gemini failed after {tries} attempts: {last[:300]}")


def parse_json(text):
    """Accept raw JSON or JSON inside ``` fences / surrounding prose."""
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        s = min([i for i in (t.find("{"), t.find("[")) if i >= 0], default=-1)
        e = max(t.rfind("}"), t.rfind("]"))
        if s >= 0 and e > s:
            return json.loads(t[s:e + 1])
        raise


def as_dict(x):
    """Models sometimes wrap a single object in a list."""
    if isinstance(x, list) and x and isinstance(x[0], dict):
        return x[0]
    return x if isinstance(x, dict) else {}


def text(prompt, tier="bulk", **kw):
    return _call([{"text": prompt}], tier=tier, **kw)


def ask_json(prompt, *, search=False, tier="bulk", **kw):
    use_search = search and search_enabled()
    out = _call([{"text": prompt}], json_out=not use_search, search=use_search, tier=tier, **kw)
    return parse_json(out)


def video_json(youtube_url, prompt):
    """Gemini watches a public YouTube video directly from its URL (short timeout, few retries)."""
    parts = [{"file_data": {"file_uri": youtube_url}}, {"text": prompt}]
    return as_dict(parse_json(_call(parts, json_out=True, temperature=0.3, tier="video", timeout=120, tries=4)))


def images_json(paths, prompt):
    parts = [{"inline_data": {"mime_type": "image/jpeg",
                              "data": base64.b64encode(open(p, "rb").read()).decode()}} for p in paths]
    parts.append({"text": prompt})
    return as_dict(parse_json(_call(parts, json_out=True, temperature=0.1, tier="bulk")))
"""Gemini REST client built for the free tier.
- Two model lists in config.yaml: "quality" (few calls: scripts, topic plan, report) and "bulk" (many calls).
- Picks real model IDs from the API's model list, so renamed/preview IDs still work.
- When a model's DAILY free quota is used up it moves to the next model at once (never sleeps for hours).
- Google Search grounding is off unless config.yaml turns it on (it isn't free for Gemini 3+ models)."""
import base64, json, re, time
import requests
from .common import CFG, env, log

BASE = "https://generativelanguage.googleapis.com/v1beta"
G = CFG["gemini"]
_available = {}      # resolved model ids (cached per run)
_exhausted = set()   # models whose daily quota is gone in this run


def search_enabled():
    return bool(G.get("search_grounding", False))


def _list_models():
    if "ids" not in _available:
        ids, token = [], None
        try:
            while True:
                r = requests.get(f"{BASE}/models", headers={"x-goog-api-key": env("GEMINI_API_KEY")},
                                 params={"pageSize": 1000, **({"pageToken": token} if token else {})}, timeout=30)
                r.raise_for_status()
                d = r.json()
                ids += [m["name"].split("/")[-1] for m in d.get("models", [])
                        if "generateContent" in m.get("supportedGenerationMethods", [])]
                token = d.get("nextPageToken")
                if not token:
                    break
        except Exception as e:
            log.warning("could not list Gemini models (%s); using config names as-is", str(e)[:120])
            ids = []
        _available["ids"] = ids
    return _available["ids"]


def resolve(tier):
    """Config preference names -> model ids this key can actually call, in preference order."""
    prefs = G.get(tier) or G.get("bulk") or []
    ids = _list_models()
    if not ids:
        return list(prefs)
    out = []
    for p in prefs:
        if p in ids:
            out.append(p)
        else:  # e.g. "gemini-3.5-flash-lite" -> "gemini-3.5-flash-lite-preview-11-2026"
            match = sorted(i for i in ids if i.startswith(p + "-"))
            if match:
                out.append(match[-1])
    return list(dict.fromkeys(out)) or list(prefs)


def _retry_seconds(text):
    m = re.search(r'"retryDelay":\s*"(\d+)s"', text)
    return int(m.group(1)) if m else None


def _call(parts, *, json_out=False, search=False, temperature=0.8, system=None, tier="bulk", timeout=150, tries=None):
    search = search and search_enabled()
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": {"temperature": temperature}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if search:  # Google Search grounding (cannot be combined with JSON mime type)
        body["tools"] = [{"google_search": {}}]
    elif json_out:
        body["generationConfig"]["responseMimeType"] = "application/json"
    tries = tries or G.get("max_retries", 6)
    models = [m for m in resolve(tier) if m not in _exhausted]
    overloaded, attempt, last = 0, 0, ""
    while attempt < tries:
        if not models:
            raise RuntimeError("All Gemini models are out of free quota for today (resets at midnight Pacific "
                               f"= 13:30 IST). Last error: {last[:200]}")
        model = models[0]
        try:
            r = requests.post(f"{BASE}/models/{model}:generateContent",
                              headers={"x-goog-api-key": env("GEMINI_API_KEY")}, json=body, timeout=timeout)
        except requests.Timeout:
            attempt += 1; last = f"timeout after {timeout}s"
            log.warning("Gemini %s timed out after %ss", model, timeout)
            continue
        last = f"{r.status_code} {r.text[:300]}"
        if r.status_code == 404:  # retired / not available for this key
            log.warning("Gemini model %s not available, trying next", model)
            _exhausted.add(model); models.pop(0)
            continue
        if r.status_code == 429:
            wait = _retry_seconds(r.text)
            if wait is None or wait > 90 or "PerDay" in r.text:  # daily quota gone -> next model now
                log.warning("Gemini %s daily free quota used up, switching model", model)
                _exhausted.add(model); models.pop(0)
                continue
            attempt += 1
            log.warning("Gemini %s per-minute limit, waiting %ss", model, wait + 2)
            time.sleep(wait + 2)
            continue
        if r.status_code == 400 and "tools" in body and re.search(r"search|ground", r.text, re.I):
            log.warning("Google Search grounding not allowed, retrying without it")
            body.pop("tools")
            if json_out:
                body["generationConfig"]["responseMimeType"] = "application/json"
            continue
        if r.status_code in (500, 502, 503, 504):
            attempt += 1; overloaded += 1
            if overloaded >= 2 and len(models) > 1:  # overloaded -> rotate to the next model
                log.warning("Gemini %s overloaded, switching to %s", model, models[1])
                models.append(models.pop(0)); overloaded = 0
                continue
            log.warning("Gemini %s %s, waiting %ss", model, r.status_code, 15 * attempt)
            time.sleep(15 * attempt)
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"Gemini {model} {r.status_code}: {r.text[:500]}")
        data = r.json()
        try:
            out = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
            if out.strip():
                return out
        except (KeyError, IndexError):
            pass
        attempt += 1
        log.warning("Gemini %s returned an empty/blocked answer, retrying", model)
        time.sleep(3)
    raise RuntimeError(f"Gemini failed after {tries} attempts: {last[:300]}")


def parse_json(text):
    """Accept raw JSON or JSON inside ``` fences / surrounding prose."""
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        s = min([i for i in (t.find("{"), t.find("[")) if i >= 0], default=-1)
        e = max(t.rfind("}"), t.rfind("]"))
        if s >= 0 and e > s:
            return json.loads(t[s:e + 1])
        raise


def as_dict(x):
    """Models sometimes wrap a single object in a list."""
    if isinstance(x, list) and x and isinstance(x[0], dict):
        return x[0]
    return x if isinstance(x, dict) else {}


def text(prompt, tier="bulk", **kw):
    return _call([{"text": prompt}], tier=tier, **kw)


def ask_json(prompt, *, search=False, tier="bulk", **kw):
    use_search = search and search_enabled()
    out = _call([{"text": prompt}], json_out=not use_search, search=use_search, tier=tier, **kw)
    return parse_json(out)


def video_json(youtube_url, prompt):
    """Gemini watches a public YouTube video directly from its URL (short timeout, few retries)."""
    parts = [{"file_data": {"file_uri": youtube_url}}, {"text": prompt}]
    return as_dict(parse_json(_call(parts, json_out=True, temperature=0.3, tier="bulk", timeout=120, tries=3)))


def images_json(paths, prompt):
    parts = [{"inline_data": {"mime_type": "image/jpeg",
                              "data": base64.b64encode(open(p, "rb").read()).decode()}} for p in paths]
    parts.append({"text": prompt})
    return as_dict(parse_json(_call(parts, json_out=True, temperature=0.1, tier="bulk")))
