"""Strategy agent: picks today's topics from the content map, hook bank, lessons and remake queue."""
import datetime as dt
from .common import CFG, LANG, log, today, parse_ts
from . import gemini, insights, research, topics
from .hooks import HOOK_TYPES

C = CFG["channel"]
P = CFG["production"]


def plan(sheet):
    n = P["videos_per_day"]
    jobs = []
    # 1) at most one remake of a real hit, and only if no remake went out in the last `remake_gap_days`
    for idea in pick_remakes(sheet):
        jobs.append({"topic": idea["topic"], "hook": idea["hook"], "hook_type": idea["hook_type"],
                     "category": "remake", "angle": "Remake of a hit with a new hook; new examples, same promise",
                     "is_remake": "yes", "idea_id": idea["idea_id"]})
        sheet.update("Ideas", idea, {"used": today()})

    # 2) new topics: never a problem we already covered in the last `topic_memory_days`
    cmap = sheet.rows("ContentMap")
    made = topics.recent_topics(cmap, today(), P.get("topic_memory_days", 30))
    wins = [r for r in cmap if r["verdict"] == "hit"]
    bank = sorted(sheet.rows("HookBank"), key=lambda h: -float(h["ratio"] or 0))[:25]
    lessons = [l["lesson"] for l in sheet.rows("Lessons")][-15:]
    report = insights.latest_summary(sheet)[:6000]
    trend = research.trending_now(sheet, 20)
    k = n - len(jobs)
    if k > 0:
        TREND_LINE = ("Use Google Search to check what AI tools/features are new or trending right now."
                      if gemini.search_enabled() else
                      "The outlier data below is live YouTube data from the last few weeks: use it to judge what is trending.")
        prompt = f"""You are the content strategist for the YouTube Shorts / Instagram Reels channel "{C['name']}".
Niche: {C['niche']}. Audience: {C['audience']}. Today is {today()}.
{TREND_LINE}

Pick {k} topics for today. Rules:
- Each topic = ONE specific, real, free (or free-tier) AI tool/feature/trick that solves ONE everyday problem.
- Think PROBLEM first, tool second: the topic must name a problem or result a normal person already wants
  (bad audio, boring notes, no interview calls, editing photos...), not "how to use <tool>".
- TRENDING THIS WEEK (real YouTube Shorts from the last 7 days, any channel, most views first). At least
  {max(1, k - 1)} of the {k} topics must ride one of these problems/trends (our own angle, never a copy):
  {[{'title': t['title'], 'views': t['views'], 'search': t['search']} for t in trend] or "no trending data today"}
- SHOWABLE RESULT: the video opens on the finished result, so pick hacks whose result can be SEEN in one second: a photo or
  picture that changes a lot (style, light, colour, background, design), or one short line of text that gets clearly better.
  Skip results that can't be shown as a still picture or one line of text (audio, voice, music, video clips, long summaries).
- SEARCHED FOR: prefer problems people type into YouTube search in plain words.
- No real people, brands, films, games or known characters as the subject.
- Must be verifiable today (tool exists, the free part is true). No rumours.
- Prefer tools that are fully free for what we show (ChatGPT/Gemini/Copilot free plans, Google tools, phone built-ins,
  open-source). Skip tools that need payment or a card for the shown result.
- PROBLEMS ALREADY COVERED in the last {P.get("topic_memory_days", 30)} days. Do NOT pick any of these problems again,
  not even with a different tool, a different number ("in 30 seconds" vs "in 60 seconds") or new wording.
  Each of the {k} topics must also be a different problem from the others:
  {made[-80:] or "none yet"}{{EXTRA}}
- What outlier videos in our niche (English AND Hinglish channels) are about, with their hooks (higher ratio = more viral).
  Hinglish hooks: adapt the idea into {LANG['name']}, never copy word for word:
  {[{'topic': h['topic'], 'hook': h['hook_line'] or h['onscreen_text'], 'type': h['hook_type'], 'ratio': h['ratio']} for h in bank]}
- Our own hits so far: {[{'topic': w['topic'], 'hook_type': w['hook_type']} for w in wins]}
- Lessons from our flops (follow them): {lessons}
- Latest competitor report (what works / hook formulas / avoid / ideas): {report}
- Mix: most topics follow proven trends/outliers; at most one explores something new.
- hook_type must be one of {HOOK_TYPES}.

Return ONLY a JSON list of {k} objects with keys:
"topic" (under 10 English words), "category" (jobs/studies/money/phone/business/creativity/daily life),
"hook" (in {LANG['name']}, max 12 words, curiosity in <3 sec), "hook_type",
"angle" (one sentence: the exact before and after the viewer will see), "reference_video_id" (outlier it borrows from, or "")."""
        taken = made + [j["topic"] for j in jobs]
        rejected = []
        for attempt in range(3):                     # ask again for any pick that repeats an old topic
            need = k - (len(jobs) - (n - k))
            if need <= 0:
                break
            extra = ("" if not rejected else
                     f"\n- These ideas were REJECTED as repeats, pick different problems: {rejected[-20:]}")
            ask = prompt.replace("{EXTRA}", extra)
            if need != k:
                ask = ask.replace(f"Pick {k} topics", f"Pick {need} topics").replace(f"JSON list of {k}", f"JSON list of {need}")
            picks = gemini.ask_json(ask, search=True, tier="quality", temperature=0.9)
            if isinstance(picks, dict):
                picks = picks.get("topics") or list(picks.values())[0]
            for p in picks[:need]:
                twin = topics.find_repeat(p.get("topic", ""), taken)
                if twin:
                    log.info("strategy: '%s' repeats '%s', skipped", p.get("topic"), twin)
                    rejected.append(p.get("topic", ""))
                    continue
                p["is_remake"] = ""
                jobs.append(p); taken.append(p["topic"])
        if len(jobs) < n:
            log.warning("strategy: only %d fresh topics today (no repeats allowed)", len(jobs))
    log.info("strategy: %s", [j["topic"] for j in jobs])
    return jobs


def pick_remakes(sheet):
    """One remake at most: of a non-remake hit, once per hit, none if a remake was made in the last gap days."""
    if not P.get("remakes_per_day"):
        return []
    posts = sheet.rows("Posts")
    gap = P.get("remake_gap_days", 7)
    t = dt.date.fromisoformat(today())
    for p in posts:
        c = parse_ts(p.get("created"))
        if p.get("is_remake") == "yes" and c and (t - c.date()).days < gap:
            return []
    remakes = {p["job_id"] for p in posts if p.get("is_remake") == "yes"}
    ideas = sheet.rows("Ideas")
    done_sources = {i["source_job"] for i in ideas if i["used"]}
    fresh = []
    for i in ideas:
        if i["used"]:
            continue
        try:
            old = (t - dt.date.fromisoformat(i["added"][:10])).days > 14
        except ValueError:
            old = False
        if i["source_job"] in done_sources or i["source_job"] in remakes or old:
            sheet.update("Ideas", i, {"used": "skipped"})      # clear the old backlog: one remake per hit
            continue
        fresh.append(i)
    fresh.sort(key=lambda i: (i["priority"] != "high", i["added"]))
    return fresh[: min(1, P["remakes_per_day"])]
