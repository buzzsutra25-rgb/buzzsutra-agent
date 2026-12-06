"""YouTube Data API v3 (research + upload) and YouTube Analytics API v2."""
import os, re, json, statistics
from .common import http, retry, log, CFG, LANG
from .google_auth import headers

DATA = "https://www.googleapis.com/youtube/v3"


@retry()
def _get(path, **params):
    return http("GET", f"{DATA}/{path}", params=params, headers=headers()).json()


def iso_seconds(d):
    """PT1M5S -> 65"""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 0
    dd, h, mi, s = (int(x or 0) for x in m.groups())
    return dd * 86400 + h * 3600 + mi * 60 + s


def search_short_channels(query, published_after, lang="en"):
    """100 quota units. Returns {channel_id: channel_title} of channels posting Shorts on the query."""
    kw = {"regionCode": CFG["research"]["search_region"]} if CFG["research"].get("search_region") else {}
    r = _get("search", part="snippet", q=query, type="video", videoDuration="short",
             relevanceLanguage=lang, order="viewCount",
             publishedAfter=published_after, maxResults=50, **kw)
    return {it["snippet"]["channelId"]: it["snippet"]["channelTitle"] for it in r.get("items", [])}


def search_trending(query, published_after, lang="en"):
    """100 quota units. Most-viewed Shorts on the query published after the date -> list of video ids."""
    kw = {"regionCode": CFG["research"]["search_region"]} if CFG["research"].get("search_region") else {}
    r = _get("search", part="id", q=query, type="video", videoDuration="short",
             relevanceLanguage=lang, order="viewCount",
             publishedAfter=published_after, maxResults=50, **kw)
    return [it["id"]["videoId"] for it in r.get("items", []) if it.get("id", {}).get("videoId")]


def channels_info(ids):
    out = {}
    for i in range(0, len(ids), 50):
        r = _get("channels", part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50]))
        for it in r.get("items", []):
            out[it["id"]] = {
                "title": it["snippet"]["title"],
                "subscribers": int(it["statistics"].get("subscriberCount", 0) or 0),
                "uploads": it["contentDetails"]["relatedPlaylists"]["uploads"],
            }
    return out


def recent_videos(uploads_playlist, limit=50):
    ids, token = [], None
    while len(ids) < limit:
        kw = {"part": "contentDetails", "playlistId": uploads_playlist, "maxResults": 50}
        if token:
            kw["pageToken"] = token
        r = _get("playlistItems", **kw)
        ids += [it["contentDetails"]["videoId"] for it in r.get("items", [])]
        token = r.get("nextPageToken")
        if not token:
            break
    return ids[:limit]


def videos_info(ids):
    out = []
    for i in range(0, len(ids), 50):
        r = _get("videos", part="snippet,statistics,contentDetails", id=",".join(ids[i:i + 50]))
        for it in r.get("items", []):
            out.append({
                "video_id": it["id"],
                "channel_id": it["snippet"]["channelId"],
                "channel": it["snippet"].get("channelTitle", ""),
                "title": it["snippet"]["title"],
                "text": (it["snippet"].get("description", "")[:400] + " " + " ".join(it["snippet"].get("tags", [])[:15])),
                "published": it["snippet"]["publishedAt"],
                "seconds": iso_seconds(it["contentDetails"].get("duration")),
                "views": int(it["statistics"].get("viewCount", 0) or 0),
                "likes": int(it["statistics"].get("likeCount", 0) or 0),
                "comments": int(it["statistics"].get("commentCount", 0) or 0),
            })
    return out


def find_outliers(videos, ratio, min_views):
    """Pure function (unit-tested): flag videos far above their channel's median."""
    if len(videos) < 5:
        return None, []
    med = statistics.median(v["views"] for v in videos) or 1
    outs = [dict(v, channel_median=int(med), ratio=round(v["views"] / med, 1))
            for v in videos if v["views"] >= ratio * med and v["views"] >= min_views]
    return int(med), sorted(outs, key=lambda x: -x["ratio"])


# ---------------- upload (1600 quota units) ----------------
def clean_text(t, max_bytes):
    """YouTube rejects '<' and '>' in titles/descriptions/tags (prompts often have <placeholders>) and
    counts limits in bytes, not characters."""
    t = str(t or "").replace("<", "‹").replace(">", "›")
    b = t.encode("utf-8")[:max_bytes]
    return b.decode("utf-8", "ignore")


def clean_tags(tags, max_total=450):
    out, total = [], 0
    for tag in tags or []:
        tag = clean_text(tag, 60).replace(",", " ").strip()
        if tag and total + len(tag) + 2 <= max_total:
            out.append(tag); total += len(tag) + 2
    return out[:15]


def upload_short(path, title, description, tags):
    meta = {
        "snippet": {"title": clean_text(title, 100) or "AI hack #shorts", "description": clean_text(description, 4900),
                    "tags": clean_tags(tags),
                    "categoryId": "28", "defaultLanguage": LANG["yt_lang"], "defaultAudioLanguage": LANG["yt_lang"]},
        "status": {"privacyStatus": CFG["posting"]["youtube_privacy"], "selfDeclaredMadeForKids": False},
    }
    size = os.path.getsize(path)
    init = http("POST", "https://www.googleapis.com/upload/youtube/v3/videos",
                params={"uploadType": "resumable", "part": "snippet,status"},
                headers={**headers(), "Content-Type": "application/json; charset=UTF-8",
                         "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
                data=json.dumps(meta))
    with open(path, "rb") as f:
        r = http("PUT", init.headers["Location"], headers={**headers(), "Content-Type": "video/mp4"},
                 data=f, timeout=900).json()
    status = r.get("status", {}).get("privacyStatus")
    if status != CFG["posting"]["youtube_privacy"]:
        log.warning("YouTube set privacy to %s (unaudited API project?)", status)
    return r["id"], status


def set_thumbnail(video_id, jpg_path):
    """50 quota units. Custom thumbnails need a phone-verified channel (youtube.com/verify)."""
    with open(jpg_path, "rb") as f:
        http("POST", "https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
             params={"videoId": video_id, "uploadType": "media"},
             headers={**headers(), "Content-Type": "image/jpeg"}, data=f.read(), timeout=300)


def set_banner(png_path):
    """Uploads the channel banner and sets it, keeping every other branding setting as it is."""
    with open(png_path, "rb") as f:
        url = http("POST", "https://www.googleapis.com/upload/youtube/v3/channelBanners/insert",
                   params={"uploadType": "media"}, headers={**headers(), "Content-Type": "image/png"},
                   data=f.read(), timeout=300).json()["url"]
    ch = http("GET", f"{DATA}/channels", params={"part": "brandingSettings", "mine": "true"}, headers=headers()).json()["items"][0]
    b = ch.get("brandingSettings", {})
    b.setdefault("image", {})["bannerExternalUrl"] = url
    http("PUT", f"{DATA}/channels", params={"part": "brandingSettings"}, headers=headers(),
         json={"id": ch["id"], "brandingSettings": {k: v for k, v in b.items() if k in ("channel", "image")}})
    return ch["id"]


# ---------------- analytics ----------------
def video_stats(video_id, start_date, end_date):
    r = http("GET", "https://youtubeanalytics.googleapis.com/v2/reports", headers=headers(), params={
        "ids": "channel==MINE", "startDate": start_date, "endDate": end_date,
        "metrics": "views,averageViewPercentage,likes,shares,subscribersGained",
        "filters": f"video=={video_id}"}).json()
    rows = r.get("rows") or [[0, 0, 0, 0, 0]]
    v = rows[0]
    return {"yt_views": int(v[0]), "yt_avg_view_pct": round(float(v[1]), 1), "yt_likes": int(v[2]),
            "yt_shares": int(v[3]), "yt_subs": int(v[4])}


def public_views(video_id):
    """Fallback when Analytics hasn't caught up yet (it lags ~2 days)."""
    info = videos_info([video_id])
    return info[0]["views"] if info else 0


# ---------------- comments (50 quota units) ----------------
def post_comment(video_id, text):
    r = http("POST", f"{DATA}/commentThreads", params={"part": "snippet"}, headers=headers(), json={
        "snippet": {"videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": text[:9900]}}}}).json()
    return r["id"]


def channel_by_handle(handle):
    r = _get("channels", part="id", forHandle=handle.lstrip("@"))
    items = r.get("items") or []
    return items[0]["id"] if items else None
