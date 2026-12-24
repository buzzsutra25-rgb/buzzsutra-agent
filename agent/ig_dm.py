"""Instagram: someone comments "AI Prompt" on a Reel -> the full prompt goes to them by DM (runs with every posting run).
If Instagram refuses the DM, the prompt is given as a reply under their comment, so nobody is left without it."""
import json, re
from .common import CFG, http, env, log, now, parse_ts
from . import instagram, telegram

P = CFG["posting"]
WANT = re.compile(r"\bprompts?\b", re.I)
DONE_KEY, TRY_KEY = "ig_dm_done", "ig_dm_tries"
DAYS = 7               # Instagram allows a private reply only within 7 days of the comment
MAX_TRIES = 3


def wants_prompt(text):
    return bool(WANT.search(str(text or ""))) and len(str(text)) <= 80


def _comments(tok, media_id):
    url = f"{instagram._host(tok)}/{media_id}/comments"
    params = {"fields": "id,text,username,timestamp", "limit": 50, "access_token": tok}
    out = []
    for _ in range(5):
        r = http("GET", url, params=params).json()
        out += r.get("data", [])
        url = (r.get("paging") or {}).get("next")
        params = None
        if not url:
            break
    return out


def _dm(tok, comment_id, text):
    http("POST", f"{instagram._host(tok)}/{env('IG_USER_ID')}/messages", params={"access_token": tok},
         json={"recipient": {"comment_id": comment_id}, "message": {"text": text}})


def _reply(tok, comment_id, text):
    http("POST", f"{instagram._host(tok)}/{comment_id}/replies", params={"access_token": tok}, data={"message": text[:2200]})


def _temporary(e):
    r = getattr(e, "response", None)
    return r is None or r.status_code >= 500 or r.status_code == 429


def run(sheet):
    if not (P.get("instagram") and P.get("instagram_dm_prompt")):
        return 0
    posts = []
    for p in sheet.rows("Posts"):
        t = parse_ts(p.get("posted_at"))
        if p.get("ig_id") and t and (now() - t).days <= P.get("dm_watch_days", 30):
            prompt = json.loads(p["description"] or "{}").get("prompt")
            if prompt:
                posts.append((p, prompt))
    if not posts:
        return 0
    tok = instagram._token(sheet)
    done = json.loads(sheet.get_state(DONE_KEY, "[]") or "[]")
    tries = json.loads(sheet.get_state(TRY_KEY, "{}") or "{}")
    me, sent, public = P.get("instagram_username", "").lower(), 0, []
    for p, prompt in posts:
        try:
            comments = _comments(tok, p["ig_id"])
        except Exception as e:
            log.warning("comments of %s not readable: %s", p["job_id"], str(e)[:200])
            continue
        for c in comments:
            cid = c["id"]
            if cid in done or str(c.get("username", "")).lower() == me or not wants_prompt(c.get("text")):
                continue
            try:
                if (now() - parse_ts(re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", c["timestamp"]))).days >= DAYS:
                    continue
            except (KeyError, ValueError, AttributeError):
                pass
            note = "Sent! Check your DMs (or message requests) 📩"
            try:
                _dm(tok, cid, f"Here's your AI prompt 👇\n\n{prompt}"[:990])
                sent += 1
            except Exception as e:
                tries[cid] = tries.get(cid, 0) + 1
                log.warning("DM for comment %s failed: %s", cid, str(e)[:300])
                if _temporary(e) and tries[cid] < MAX_TRIES:
                    sheet.set_state(TRY_KEY, json.dumps(tries))
                    continue                                  # next posting run tries again
                note = f"Here you go 👇\n\n{prompt}"
                public.append(str(e)[:250])
            tries.pop(cid, None)
            done = (done + [cid])[-1500:]
            sheet.set_state(DONE_KEY, json.dumps(done))       # saved before the reply: never answer anyone twice
            try:
                _reply(tok, cid, note)
            except Exception as e:
                log.warning("reply to %s failed: %s", cid, str(e)[:200])
    if sent:
        telegram.send(f"📩 Sent the AI prompt by DM to {sent} Instagram commenter(s)")
    if public:
        telegram.send(f"⚠ Instagram refused {len(public)} DM(s), so I replied with the prompt under the comment instead.\n"
                      f"Reason: {public[-1]}\nIf it mentions permission: the token needs instagram_business_manage_messages.")
    return sent
