"""Research agent.
1) TRENDING (topic-first): problem-based searches for the most-watched Shorts of the last 7 days, any channel.
2) Competitors: discover niche Shorts channels, read their last 30 Shorts, flag outliers.
   Each language keeps only its best channels (by typical views), so searching never stalls."""
import datetime as dt
import re
from collections import Counter
from .common import CFG, log, today, now
from . import youtube as yt

R = CFG["research"]

AI_WORDS = re.compile(r"(\bai\b|\ba\.i\.|artificial intelligence|chat ?gpt|\bgpt|gemini|claude|copilot|prompts?\b|"
                      r"perplexity|midjourney|canva|\btools?\b|\bapps?\b|automation|automate|grok|\bllm|\bbots?\b|"
                      r"deepseek|notebooklm|websites?\b|chatbot|nano ?banana|\bveo\b|sora|kling|runway|capcut|heygen|"
                      r"elevenlabs|suno|hedra|lovable|bolt\.new|cursor|meta ai|\bagents?\b|एआई)", re.I)
INACTIVE = ("off-topic", "pruned")


def relevance(titles):
    """Pure function (unit-tested): share of a channel's recent Short titles that are about AI tools."""
    titles = [t for t in titles if t]
    return round(sum(1 for t in titles if AI_WORDS.search(t)) / len(titles), 2) if titles else 0.0


def is_ai(video):
    return bool(AI_WORDS.search(video.get("title", "") + " " + video.get("text", "")))


def per_lang_cap():
    return max(R["min_channels_per_language"], R["max_channels"] // 2)


def trending(sheet):
    """Most-watched AI Shorts of the last N days for problem-based searches, from ANY channel."""
    qs_all = R.get("trend_queries") or {}
    days = R.get("trend_days", 7)
    after = (now() - dt.timedelta(days=days)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    known = {o["video_id"] for o in sheet.rows("Outliers")}
    found = {}
    for lang, qs in qs_all.items():
        if not qs:
            continue
        idx = int(sheet.get_state(f"trend_idx_{lang}", "0") or 0)
        n = min(len(qs), R.get("trend_searches_per_day", 3))
        for k in range(n):
            q = qs[(idx + k) % len(qs)]
            try:
                ids = yt.search_trending(q, after, lang)
            except Exception as e:
                log.warning("trend search '%s' failed: %s", q, str(e)[:150])
                continue
            log.info("trend [%s] '%s' -> %d Shorts", lang, q, len(ids))
            for i in ids:
                found.setdefault(i, (q, lang))
        sheet.set_state(f"trend_idx_{lang}", str((idx + n) % len(qs)))
    new_ids = [i for i in found if i not in known]
    vids = yt.videos_info(new_ids) if new_ids else []
    keep = []
    for v in vids:
        if not (0 < v["seconds"] <= R["max_short_seconds"]) or v["views"] < R.get("trend_min_views", 50000) or not is_ai(v):
            continue
        age = max(0.5, (now() - dt.datetime.fromisoformat(v["published"].replace("Z", "+00:00"))).total_seconds() / 86400)
        v["per_day"] = int(v["views"] / age)
        keep.append(v)
    keep.sort(key=lambda v: -v["per_day"])
    keep = keep[: R.get("trend_keep_per_day", 15)]
    for v in keep:
        # ratio = views per day in units of 10k, so it ranks next to channel outliers in the hook bank
        sheet.add("Outliers", {"video_id": v["video_id"], "channel_id": v["channel_id"], "channel": v["channel"],
                               "title": v["title"], "views": v["views"], "channel_median": "", "published": v["published"],
                               "ratio": round(max(3.0, v["per_day"] / 10000), 1), "found_on": today(), "hook_done": "",
                               "source": f"trend: {found[v['video_id']][0]}"})
    log.info("trending: %d searches found %d Shorts, %d new AI Shorts over %s views saved",
             sum(min(len(q), R.get("trend_searches_per_day", 3)) for q in qs_all.values() if q),
             len(found), len(keep), f"{R.get('trend_min_views', 50000):,}")
    return len(keep)


def trending_now(sheet, limit=15):
    """This week's trending Shorts (newest research first, then most views) for the Strategy + Title agents."""
    cutoff = (now() - dt.timedelta(days=R.get("trend_days", 7))).strftime("%Y-%m-%d")
    rows = [o for o in sheet.rows("Outliers") if str(o.get("source", "")).startswith("trend") and o["found_on"] >= cutoff]
    rows.sort(key=lambda o: -int(float(o["views"] or 0)))
    return [{"title": o["title"], "views": int(float(o["views"] or 0)), "channel": o["channel"],
             "search": o["source"][7:], "video_id": o["video_id"]} for o in rows[:limit]]


def prune(sheet):
    """Keep only each language's best channels by typical views; the rest stop being scanned."""
    cap = per_lang_cap()
    for lang in {c.get("lang", "") for c in sheet.rows("Channels")}:
        active = [c for c in sheet.rows("Channels") if c.get("lang", "") == lang and c.get("source") not in INACTIVE]
        if len(active) <= cap:
            continue
        active.sort(key=lambda c: -int(float(c.get("median_views") or 0)))
        for c in active[cap:]:
            sheet.update("Channels", c, {"source": "pruned"})
            log.info("pruned %s channel %s (median %s views)", lang, c.get("title") or c["channel_id"], c.get("median_views") or 0)


def discover_channels(sheet):
    rows = sheet.rows("Channels")
    tracked = {c["channel_id"]: c.get("lang", "") for c in rows}
    on_topic = {c["channel_id"] for c in rows if c.get("source") not in INACTIVE}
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
        take = good[: max(need, 2)]  # fill the minimum, else try up to 2 new channels a day (prune keeps the best)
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
    recheck = sheet.get_state("relevance_version", "1") != "2"   # one-time: re-test channels dropped by the old, narrower check
    new = 0
    for c in chans:
        meta = info.get(c["channel_id"])
        if not meta or c.get("source") == "pruned" or (c.get("source") == "off-topic" and not recheck):
            continue
        ids = yt.recent_videos(meta["uploads"], limit=60)
        vids = [v for v in yt.videos_info(ids) if 0 < v["seconds"] <= R["max_short_seconds"]][: R["reels_per_channel"]]
        rel = relevance([v["title"] + " " + v.get("text", "") for v in vids])
        need_rel = R.get("min_relevance", 0.25) / (2 if AI_WORDS.search(meta["title"]) else 1)
        if c.get("source") == "off-topic":
            if rel < need_rel:
                continue
            c["source"] = "search"
            log.info("restoring %s channel %s (%d%% AI-tool Shorts)", c.get("lang"), meta["title"], rel * 100)
        if c.get("source") == "search" and rel < need_rel:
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
            sheet.add("Outliers", {**o, "channel": meta["title"], "found_on": today(), "hook_done": "", "source": "channel"})
            known.add(o["video_id"])
            new += 1
    if recheck:
        sheet.set_state("relevance_version", "2")
    log.info("research: %d channels scanned, %d new outliers", len(chans), new)
    return new


def run(sheet):
    t = 0
    try:
        t = trending(sheet)
    except Exception as e:  # trending must never stop competitor research
        log.warning("trending search failed: %s", e)
    discover_channels(sheet)
    n = scan(sheet)
    prune(sheet)
    return t + n
