"""Instagram API with Instagram Login: publish Reels by direct (resumable) upload; read insights.
Token lives in the Sheet 'State' tab (ig_token) so the agent can refresh it every few weeks by itself."""
import os, time
from .common import CFG, env, http, log, now, parse_ts

V = CFG["posting"]["instagram_api_version"]
G = f"https://graph.instagram.com/{V}"


def _token(sheet):
    tok = sheet.get_state("ig_token") or env("IG_ACCESS_TOKEN")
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


def publish_reel(sheet, path, caption):
    tok = _token(sheet)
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
    r = http("POST", f"{G}/{uid}/media_publish", params={"access_token": tok}, data={"creation_id": cid}).json()
    return r["id"]


def reel_stats(sheet, media_id):
    tok = _token(sheet)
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
    r = http("POST", f"{G}/{media_id}/comments", params={"access_token": _token(sheet)},
             data={"message": text[:2200]}).json()
    return r.get("id")
