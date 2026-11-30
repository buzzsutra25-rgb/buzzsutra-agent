"""Minimal Gemini REST client (free tier friendly: backs off on 429)."""
import base64, json, re, time
import requests
from .common import CFG, env, log

URL = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"


def _call(parts, *, json_out=False, search=False, temperature=0.8, system=None, timeout=150, tries=None):
    body = {"contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": temperature}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    if search:  # Google Search grounding (cannot be combined with JSON mime type)
        body["tools"] = [{"google_search": {}}]
    elif json_out:
        body["generationConfig"]["responseMimeType"] = "application/json"
    tries = tries or CFG["gemini"]["max_retries"]
    models = list(CFG["gemini"].get("models") or [CFG["gemini"]["model"]])
    overloaded = 0
    for i in range(tries):
        url = URL.format(m=models[0])
        try:
            r = requests.post(url, headers={"x-goog-api-key": env("GEMINI_API_KEY")}, json=body, timeout=timeout)
        except requests.Timeout:
            if i < tries - 1:
                log.warning("Gemini timed out after %ss, retrying", timeout)
                continue
            raise RuntimeError(f"Gemini timed out after {timeout}s")
        if r.status_code == 404 and len(models) > 1:  # model retired/renamed -> next one in the list
            log.warning("Gemini model %s not available, falling back to %s", models[0], models[1])
            models.pop(0)
            continue
        if r.status_code in (500, 503):
            overloaded += 1
            if overloaded >= 2 and len(models) > 1:  # this model is overloaded -> try the next one
                log.warning("Gemini %s overloaded, switching to %s", models[0], models[1])
                models.append(models.pop(0)); overloaded = 0
                continue
        if r.status_code in (429, 500, 503) and i < tries - 1:
            wait = 20 * (i + 1)
            m = re.search(r'"retryDelay":\s*"(\d+)s"', r.text)
            if m:
                wait = int(m.group(1)) + 2
            log.warning("Gemini %s, waiting %ss", r.status_code, wait)
            time.sleep(wait)
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"Gemini {r.status_code}: {r.text[:500]}")
        data = r.json()
        try:
            return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError):
            if i < tries - 1:
                log.warning("Gemini empty/blocked response, retrying: %s", str(data)[:300])
                time.sleep(5)
                continue
            raise RuntimeError(f"Gemini returned no text: {str(data)[:500]}")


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


def text(prompt, **kw):
    return _call([{"text": prompt}], **kw)


def ask_json(prompt, *, search=False, **kw):
    out = _call([{"text": prompt}], json_out=not search, search=search, **kw)
    return parse_json(out)


def video_json(youtube_url, prompt):
    """Gemini watches a public YouTube video directly from its URL (short timeout, few retries)."""
    parts = [{"file_data": {"file_uri": youtube_url}}, {"text": prompt}]
    return parse_json(_call(parts, json_out=True, temperature=0.3, timeout=120, tries=3))


def images_json(paths, prompt):
    parts = [{"inline_data": {"mime_type": "image/jpeg",
                              "data": base64.b64encode(open(p, "rb").read()).decode()}} for p in paths]
    parts.append({"text": prompt})
    return parse_json(_call(parts, json_out=True, temperature=0.1))
