"""Competitor report: per-channel numbers + Gemini's 'what is working' summary.
Sent in full on Telegram, saved in the Sheet's Insights tab, and fed to the Strategy agent."""
from collections import defaultdict
from .common import CFG, LANG, log, today, now, parse_ts, jdump
from . import gemini, telegram


def build(sheet):
    chans = sheet.rows("Channels")
    outs = sheet.rows("Outliers")
    bank = {h["video_id"]: h for h in sheet.rows("HookBank")}
    by_ch = defaultdict(list)
    for o in outs:
        by_ch[o["channel_id"]].append(o)
    table = []
    for c in chans:
        if c.get("source") in ("off-topic", "pruned"):
            continue
        o = sorted(by_ch.get(c["channel_id"], []), key=lambda x: -float(x["ratio"] or 0))
        hooks = [{"title": x["title"], "views": x["views"], "ratio": x["ratio"],
                  "hook": (bank.get(x["video_id"]) or {}).get("hook_line") or (bank.get(x["video_id"]) or {}).get("onscreen_text", ""),
                  "hook_type": (bank.get(x["video_id"]) or {}).get("hook_type", ""),
                  "why": (bank.get(x["video_id"]) or {}).get("why_it_works", "")} for x in o[:5]]
        table.append({"channel": c["title"] or c["channel_id"], "lang": "Hinglish/Hindi" if c.get("lang") == "hi" else "English",
                      "subscribers": c["subscribers"],
                      "median_views": c["median_views"], "outliers": len(o), "top": hooks})
    return table


def report(sheet):
    table = build(sheet)
    if not table:
        return None
    prompt = f"""You are a YouTube Shorts strategist. Below is real data on {len(table)} AI-tools Shorts
channels in our niche, both English and Hinglish/Hindi (median views of their last 30 Shorts, and their outlier Shorts with hooks).
Data: {jdump(table)}

Write a COMPLETE, specific competitor report for our new channel "{CFG['channel']['name']}" in simple English.
Our videos are in {LANG['name']}. Compare what works in English vs Hinglish channels, and say which winning Hinglish
ideas/hooks we should ADAPT (not translate word for word) for our audience.
Return JSON:
{{
 "per_channel": [{{"channel": "...", "summary": "2 sentences: what this channel does and what works for it"}}],
 "what_works": ["8-10 specific findings with numbers from the data: hook types, topics, title patterns, formats, length"],
 "english_vs_hinglish": ["3-4 differences between what wins in English vs Hinglish channels"],
 "hook_formulas": ["6 reusable hook templates in {LANG['name']} with [blanks], based on the winners"],
 "avoid": ["4 things that clearly do not work"],
 "ideas": ["10 specific video ideas for us, each 'topic — hook'"]
}}"""
    r = gemini.as_dict(gemini.ask_json(prompt, tier="quality", temperature=0.4))
    summ = {x["channel"]: x["summary"] for x in r.get("per_channel", [])}
    rows = []
    for t in table:
        best = t["top"][0] if t["top"] else {}
        rows.append({"date": today(), "channel": t["channel"], "lang": t["lang"], "subscribers": t["subscribers"],
                     "median_views": t["median_views"], "outliers": t["outliers"], "best_video": best.get("title", ""),
                     "best_views": best.get("views", ""), "best_ratio": best.get("ratio", ""),
                     "hooks_seen": " | ".join(f"{h['hook_type']}: {h['hook']}" for h in t["top"][:3] if h["hook"])[:900],
                     "summary": summ.get(t["channel"], "")})
    rows.append({"date": today(), "channel": "== OVERALL ==", "summary": jdump(
        {k: r.get(k, []) for k in ("what_works", "english_vs_hinglish", "hook_formulas", "avoid", "ideas")})[:45000]})
    sheet.add("Insights", rows)
    sheet.set_state("last_report", now().isoformat(timespec="minutes"))

    msg = [f"🔎 COMPETITOR REPORT — {today()} ({len(table)} channels)", ""]
    for i, t in enumerate(sorted(table, key=lambda x: -int(x["median_views"] or 0)), 1):
        best = t["top"][0] if t["top"] else None
        msg.append(f"{i}. {t['channel']} [{t['lang']}] — {int(t['subscribers'] or 0):,} subs, typical Short {int(t['median_views'] or 0):,} views, "
                   f"{t['outliers']} outliers")
        if best:
            msg.append(f"   🔥 Best: \"{best['title'][:70]}\" {int(best['views']):,} views ({best['ratio']}x)")
            if best["hook"]:
                msg.append(f"   🎣 Hook ({best['hook_type']}): {best['hook'][:120]}")
        if summ.get(t["channel"]):
            msg.append(f"   ➜ {summ[t['channel']]}")
    for title, key in (("✅ WHAT'S WORKING", "what_works"), ("🇬🇧 vs 🇮🇳 ENGLISH vs HINGLISH", "english_vs_hinglish"),
                       ("🎣 HOOK FORMULAS", "hook_formulas"),
                       ("⛔ AVOID", "avoid"), ("💡 IDEAS FOR BUZZSUTRA", "ideas")):
        msg += ["", title] + [f"• {x}" for x in r.get(key, [])]
    telegram.send("\n".join(msg))
    log.info("competitor report sent (%d channels)", len(table))
    return r


def due(sheet):
    last = parse_ts(sheet.get_state("last_report"))
    return not last or (now() - last).days >= CFG["research"]["report_every_days"]


def latest_summary(sheet):
    rows = [r for r in sheet.rows("Insights") if r["channel"] == "== OVERALL =="]
    return rows[-1]["summary"] if rows else ""
