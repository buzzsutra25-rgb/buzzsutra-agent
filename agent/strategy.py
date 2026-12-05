"""Strategy agent: picks today's topics from the content map, hook bank, lessons and remake queue."""
from .common import CFG, LANG, log, today
from . import gemini, insights, research
from .hooks import HOOK_TYPES

C = CFG["channel"]
P = CFG["production"]


def plan(sheet):
    n = P["videos_per_day"]
    jobs = []
    # 1) remakes of our own hits first (exploit)
    ideas = [i for i in sheet.rows("Ideas") if not i["used"]]
    ideas.sort(key=lambda i: (i["priority"] != "high", i["added"]))
    for idea in ideas[: P["remakes_per_day"]]:
        jobs.append({"topic": idea["topic"], "hook": idea["hook"], "hook_type": idea["hook_type"],
                     "category": "remake", "angle": "Remake of a hit with a new hook; new examples, same promise",
                     "is_remake": "yes", "idea_id": idea["idea_id"]})
        sheet.update("Ideas", idea, {"used": today()})

    # 2) new topics
    made = [r["topic"] for r in sheet.rows("ContentMap")]
    cmap = sheet.rows("ContentMap")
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
  Our only Short that took off so far was "Make phone audio sound studio-quality" — a pain everyone has.
- TRENDING THIS WEEK (real YouTube Shorts from the last 7 days, any channel, most views first). At least
  {max(1, k - 1)} of the {k} topics must ride one of these problems/trends (our own angle, never a copy):
  {[{'title': t['title'], 'views': t['views'], 'search': t['search']} for t in trend] or "no trending data today"}
- Must be verifiable today (tool exists, the free part is true). No rumours.
- Prefer tools that are fully free for what we show (ChatGPT/Gemini/Copilot free plans, Google tools, phone built-ins,
  open-source). Skip tools that need payment or a card for the shown result.
- Do NOT repeat these topics already made: {made[-60:]}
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
"angle" (one sentence: what the viewer will see and get), "reference_video_id" (outlier it borrows from, or "")."""
        picks = gemini.ask_json(prompt, search=True, tier="quality", temperature=0.9)
        if isinstance(picks, dict):
            picks = picks.get("topics") or list(picks.values())[0]
        for p in picks[:k]:
            p["is_remake"] = ""
            jobs.append(p)
    log.info("strategy: %s", [j["topic"] for j in jobs])
    return jobs
