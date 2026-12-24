"""AI images for the videos (free). Every video opens on its result, so a video without an image is never made.
1) Cloudflare Workers AI (FLUX, free daily allowance, no watermark) when secrets CF_ACCOUNT_ID + CF_API_TOKEN exist.
2) Pollinations without a key: about 1 image per 45 s, small "pollinations.ai" mark in the corner."""
import base64, os, random, time
from urllib.parse import quote
import requests
from .common import CFG, env, log
from . import gemini

I = CFG.get("images") or {}
CF_MODEL = "@cf/black-forest-labs/flux-1-schnell"
SAFE = " No text, no letters, no logos, no watermark."
EFFECTS = ("none", "blur", "dark", "bw")


def _cloudflare(prompt, seed):
    r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{env('CF_ACCOUNT_ID')}/ai/run/{CF_MODEL}",
                      headers={"Authorization": f"Bearer {env('CF_API_TOKEN')}"},
                      json={"prompt": prompt[:2000], "steps": 8, "seed": seed}, timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"Cloudflare {r.status_code}: {r.text[:200]}")
    return base64.b64decode(r.json()["result"]["image"])


def _pollinations(prompt, seed):
    url = (f"https://image.pollinations.ai/prompt/{quote(prompt[:900], safe='')}"
           f"?width=1024&height=1024&seed={seed}&model=flux")
    tries, last = I.get("max_tries", 14), ""
    for i in range(tries):
        try:
            r = requests.get(url, timeout=150)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"):
                return r.content
            last = f"{r.status_code} {r.headers.get('content-type', '')}"
        except requests.RequestException as e:
            last = str(e)[:120]
        if i < tries - 1:
            log.info("image not ready (%s), waiting 50 s", last)
            time.sleep(50)                      # free tier: 1 image per 45 s
    raise RuntimeError(f"Pollinations gave no image after {tries} tries: {last}")


def generate(prompt, path, seed):
    data = None
    if env("CF_ACCOUNT_ID", required=False) and env("CF_API_TOKEN", required=False):
        try:
            data = _cloudflare(prompt + SAFE, seed)
        except Exception as e:
            log.warning("Cloudflare image failed (%s), using Pollinations", str(e)[:200])
    if data is None:
        data = _pollinations(prompt + SAFE, seed)
    if len(data) < 5000 or not (data[:2] == b"\xff\xd8" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[8:12] == b"WEBP"):
        raise RuntimeError("image service returned a broken image")
    with open(path, "wb") as f:
        f.write(data)
    return path


def looks_ok(path, prompt):
    """Gemini looks at the picture once. If the check itself fails, the picture is used."""
    try:
        r = gemini.images_json([path], f"""This AI image will open a short video. It should show: {prompt}
Return JSON {{"ok": true/false, "problem": "..."}}. ok=false only if it is clearly wrong: main subject missing, badly
deformed face/hands/body, sexual or violent content, a recognisable real person, brand or copyrighted character.""")
        if r.get("ok", True):
            return True
        log.info("image rejected: %s", r.get("problem"))
        return False
    except Exception as e:
        log.warning("image check skipped: %s", str(e)[:120])
        return True


def _good(prompt, path, seed):
    for i in range(2):                           # one new try with another seed if the picture is bad
        generate(prompt, path, seed + i)
        if looks_ok(path, prompt):
            return path
    raise RuntimeError(f"no usable AI image for: {prompt[:80]}")


def prepare(script, folder, job_id):
    """Makes the pictures named in script['visuals'] and stores their paths in script['images']."""
    v = script["visuals"]
    seed = random.randint(1, 10 ** 6)
    img = {"kind": v["kind"], "after": _good(v["result_prompt"], os.path.join(folder, f"{job_id}_after.jpg"), seed),
           "before": "", "effect": "none"}
    if v["kind"] == "photo":
        if v.get("before_effect", "none") != "none":
            img["effect"] = v["before_effect"]            # same picture, made blurry / dark / black-and-white
            img["before"] = img["after"]
        else:
            img["before"] = _good(v["before_prompt"], os.path.join(folder, f"{job_id}_before.jpg"), seed)
    script["images"] = img
    return img
