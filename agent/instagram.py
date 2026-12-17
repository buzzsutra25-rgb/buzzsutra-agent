"""Instagram API: publish Reels by direct (resumable) upload; read insights.
Works with both token types Meta hands out:
 - Instagram Login tokens ("IG..."): graph.instagram.com, expire after 60 days -> refreshed here every 20 days
   (kept in the Sheet 'State' tab as ig_token).
 - Unified/Facebook Login system-user tokens ("EAA..."): graph.facebook.com, never expire -> no refresh."""
import datetime as dt, os, re, time
from .common import CFG, env, http, log, now, parse_ts

V = CFG["posting"]["instagram_api_version"]


def is_ig_token(tok):
    return str(tok).startswith("IG")


def _host(tok):
    return f"https://graph.instagram.com/{V}" if is_ig_token(tok) else f"https://graph.facebook.com/{V}"


def _token(sheet):
    secret = env("IG_ACCESS_TOKEN")
    saved = sheet.get_state("ig_token")
    tok = saved if saved and is_ig_token(saved) and is_ig_token(secret) else secret   # a new secret always wins over another type
    if not is_ig_token(tok):
        return tok                       # system-user token: never expires
    last = parse_ts(sheet.get_state("ig_token_refreshed"))
    if not last or (now() - last).days >= 20:  # long-lived tokens last 60 days
        try:
            r = http("GET", "https://graph.instagram.com/refresh_access_token",
                     params={"grant_type": "ig_refresh_token", "access_token": tok}).json()
            tok = r["access_token"]
            sheet.set_state("ig_token", tok)
            sheet.set_state("ig_token_refreshed", now().isoformat())
            log.info("Instagram token refreshed")
        except Exception as e:
            log.warning("Instagram token refresh failed: %s", e)
    return tok


def _norm(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()[:80]


def find_posted(sheet, caption, since):
    """Id of a Reel on our account with this caption posted after `since`, else None. Raises if Instagram can't be read."""
    tok = _token(sheet)
    r = http("GET", f"{_host(tok)}/{env('IG_USER_ID')}/media",
             params={"fields": "id,caption,timestamp", "limit": 25, "access_token": tok}).json()
    want = _norm(caption[:2200])
    for m in r.get("data", []):
        try:
            ts = dt.datetime.strptime(m.get("timestamp", ""), "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            ts = None
        if _norm(m.get("caption")) == want and (ts is None or ts >= since - dt.timedelta(minutes=10)):
            return m["id"]
    return None


def publish_reel(sheet, path, caption, tries=2, since=None):
    """Meta sometimes rejects an upload with ProcessingFailedError; a fresh container usually goes through.
    since = when this video was first tried: before ANY retry we look for it on the account first, so an upload that
    Meta reported as failed but actually published is never posted twice."""
    start = now()
    if since is not None:
        found = find_posted(sheet, caption, since)      # can't read the account -> raise, don't risk a duplicate
        if found:
            log.info("Instagram Reel already on the account (%s), not posting again", found)
            return found
    for i in range(tries):
        try:
            return _publish_reel(sheet, path, caption)
        except Exception as e:
            try:
                found = find_posted(sheet, caption, since or start)
            except Exception as e2:
                log.warning("could not check Instagram for the Reel: %s", e2)
                found = None
            if found:
                log.info("Instagram reported an error but the Reel is live (%s)", found)
                return found
            if i == tries - 1 or "ProcessingFailed" not in str(e) and "processing error" not in str(e):
                raise
            log.warning("Instagram upload failed (%s), retrying with a new container in 60 s", str(e)[:120])
            time.sleep(60)


def _publish_reel(sheet, path, caption):
    tok = _token(sheet)
    G = _host(tok)
    uid = env("IG_USER_ID")
    c = http("POST", f"{G}/{uid}/media", params={"access_token": tok}, data={
        "media_type": "REELS", "upload_type": "resumable", "caption": caption[:2200],
        "share_to_feed": "true", "thumb_offset": "150"}).json()   # 0.15 s = our cover frame
    cid = c["id"]
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        http("POST", f"https://rupload.facebook.com/ig-api-upload/{V}/{cid}",
             headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size)},
             data=f, timeout=900)
    for _ in range(40):  # processing usually takes 30-90 s
        st = http("GET", f"{G}/{cid}", params={"fields": "status_code,status", "access_token": tok}).json()
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") == "ERROR":
            raise RuntimeError(f"Instagram processing error: {st}")
        time.sleep(10)
    else:
        raise RuntimeError("Instagram processing timed out")
    try:
        r = http("POST", f"{G}/{uid}/media_publish", params={"access_token": tok}, data={"creation_id": cid}).json()
        return r["id"]
    except Exception:
        time.sleep(20)          # Meta sometimes errors/times out here although the Reel went live
        raise


def reel_stats(sheet, media_id):
    tok = _token(sheet)
    G = _host(tok)
    out = {}
    for metric in ("views", "saved", "shares"):
        try:
            r = http("GET", f"{G}/{media_id}/insights", params={"metric": metric, "access_token": tok}).json()
            out[metric] = int(r["data"][0]["values"][0]["value"])
        except Exception as e:
            log.warning("IG metric %s unavailable: %s", metric, e)
            out[metric] = ""
    return {"ig_views": out["views"], "ig_saves": out["saved"], "ig_shares": out["shares"]}


def comment(sheet, media_id, text):
    tok = _token(sheet)
    r = http("POST", f"{_host(tok)}/{media_id}/comments", params={"access_token": tok},
             data={"message": text[:2200]}).json()
    return r.get("id")
