"""Research agent: discover niche Shorts channels, read their last 30 Shorts, flag outliers."""
import datetime as dt
import re
from collections import Counter
from .common import CFG, log, today, now
from . import youtube as yt

R = CFG["research"]

AI_WORDS = re.compile(r"(\bai\b|\ba\.i\.|chatgpt|\bgpt|gemini|claude|copilot|prompt|perplexity|midjourney|"
                      r"canva|\btools?\b|\bapps?\b|automation|grok|\bllm|\bbot\b|deepseek|notebooklm|एआई)", re.I)


def relevance(titles):
    """Pure function (unit-tested): share of a channel's recent Short titles that are about AI tools."""
    titles = [t for t in titles if t]
    return round(sum(1 for t in titles if AI_WORDS.search(t)) / len(titles), 2) if titles else 0.0


def discover_channels(sheet):
    rows = sheet.rows("Channels")
    tracked = {c["channel_id"]: c.get("lang", "") for c in rows}
    on_topic = {c["channel_id"] for c in rows if c.get("source") != "off-topic"}
    for ch in R.get("extra_channels") or []:
        cid = ch.get("id")
        if not cid and ch.get("handle"):
            try:
                cid = yt.channel_by_handle(ch["handle"])
            except Exception as e:
                log.warning("handle %s not found: %s", ch["handle"], e)
        if cid and cid not in tracked:
            sheet.add("Channels", {"channel_id": cid, "lang": ch.get("lang", "en"), "source": "seed", "added": today()})
            tracked[cid] = ch.get("lang", "en")
            on_topic.add(cid)
    after = (now() - dt.timedelta(days=30)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    per_lang_min = R["min_channels_per_language"]
    for lang, qs in R["search_queries"].items():
        if len(on_topic) >= R["max_channels"]:
            return
        have = sum(1 for cid, v in tracked.items() if v == lang and cid in on_topic)
        need = max(0, per_lang_min - have)
        budget = 3 if need else R["searches_per_day"]   # 3 searches = 300 quota units max per language
        idx = int(sheet.get_state(f"search_idx_{lang}", "0") or 0)
        seen = Counter()
        k = 0
        while k < budget:
            q = qs[(idx + k) % len(qs)]
            found = yt.search_short_channels(q, after, lang)
            log.info("search [%s] '%s' -> %d channels", lang, q, len(found))
            seen.update(found.keys())
            k += 1
            if need and len([c for c in seen if c not in tracked]) >= need + 3:
                break
        sheet.set_state(f"search_idx_{lang}", str((idx + k) % len(qs)))
        cands = [c for c, _ in seen.most_common() if c not in tracked]
        info = yt.channels_info(cands[:50])
        good = [c for c in cands if c in info and info[c]["subscribers"] >= 5000]
        if len(good) < need:  # small niche: relax the audience filter
            good += [c for c in cands if c in info and c not in good and info[c]["subscribers"] >= 500]
        room = R["max_channels"] - len(on_topic)
        take = good[: min(room, max(need, 2))]  # fill the minimum, else add up to 2 new channels a day
        for cid in take:
            sheet.add("Channels", {"channel_id": cid, "lang": lang, "title": info[cid]["title"],
                                   "subscribers": info[cid]["subscribers"], "source": "search", "added": today()})
            tracked[cid] = lang
            on_topic.add(cid)
            log.info("tracking new %s channel %s", lang, info[cid]["title"])


def scan(sheet):
    known = {o["video_id"] for o in sheet.rows("Outliers")}
    chans = sheet.rows("Channels")
    info = yt.channels_info([c["channel_id"] for c in chans])
    cutoff = now() - dt.timedelta(days=90)
    new = 0
    for c in chans:
        meta = info.get(c["channel_id"])
        if not meta or c.get("source") == "off-topic":
            continue
        ids = yt.recent_videos(meta["uploads"], limit=60)
        vids = [v for v in yt.videos_info(ids) if 0 < v["seconds"] <= R["max_short_seconds"]][: R["reels_per_channel"]]
        rel = relevance([v["title"] for v in vids])
        if c.get("source") == "search" and rel < R.get("min_relevance", 0.3):
            sheet.update("Channels", c, {"title": meta["title"], "source": "off-topic",
                                         "last_scanned": now().isoformat(timespec="minutes")})
            log.info("dropping off-topic channel %s (only %d%% AI-tool Shorts)", meta["title"], rel * 100)
            continue
        med, outs = yt.find_outliers(vids, R["outlier_ratio"], R["min_views"])
        sheet.update("Channels", c, {"title": meta["title"], "subscribers": meta["subscribers"],
                                     "median_views": med or "", "last_scanned": now().isoformat(timespec="minutes")})
        for o in outs:
            pub = dt.datetime.fromisoformat(o["published"].replace("Z", "+00:00"))
            if o["video_id"] in known or pub < cutoff:
                continue
            sheet.add("Outliers", {**o, "channel": meta["title"], "found_on": today(), "hook_done": ""})
            known.add(o["video_id"])
            new += 1
    log.info("research: %d channels scanned, %d new outliers", len(chans), new)
    return new


def run(sheet):
    discover_channels(sheet)
    return scan(sheet)
