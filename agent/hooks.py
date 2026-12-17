"""Hook agent: watches each outlier Short and saves how it starts into the HookBank.
Also writes fresh hooks for remaking our own hits."""
import time
from .common import CFG, LANG, log, today, jdump
from . import gemini

HOOK_TYPES = ["Question", "Shock stat", "Myth buster", "Story", "Mistake/Warning",
              "Challenge", "Secret hack", "Comparison", "List", "POV"]

WATCH_PROMPT = f"""You are studying a viral YouTube Short to learn its HOOK (first 3 seconds).
Return JSON with keys:
 "hook_line": exact first spoken sentence, in its original language/script (empty if no speech),
 "onscreen_text": text shown on screen in the first 3 seconds,
 "hook_type": one of {HOOK_TYPES},
 "topic": the video's topic in under 10 English words,
 "why_it_works": one sentence on why viewers keep watching."""


TITLES_PROMPT = f"""These are viral YouTube Shorts (title + views) from AI-tools channels. For Shorts, the title is
usually the hook. For EACH video return its hook analysis.
Return a JSON list, one object per video, same order, with keys:
 "video_id", "hook_line" (the hook as it would be said, original language), "onscreen_text" (the title),
 "hook_type" (one of {HOOK_TYPES}), "topic" (under 10 English words), "why_it_works" (one sentence).
Videos: """


def _order(pending):
    """Best outliers first, round-robin across channels so every competitor gets analysed."""
    pending.sort(key=lambda o: -float(o["ratio"] or 0))
    by_ch = {}
    for o in pending:
        by_ch.setdefault(o["channel_id"], []).append(o)
    order = []
    while any(by_ch.values()):
        for ch in list(by_ch):
            if by_ch[ch]:
                order.append(by_ch[ch].pop(0))
    return order


def _save(sheet, o, h, how):
    sheet.add("HookBank", {"video_id": o["video_id"], "ratio": o["ratio"], "added": today(),
                           **{k: h.get(k, "") for k in ("hook_line", "onscreen_text", "hook_type", "topic", "why_it_works")}})
    sheet.update("Outliers", o, {"hook_done": how})


def run(sheet):
    R = CFG["research"]
    todo = _order([o for o in sheet.rows("Outliers") if not o["hook_done"]])[: R["hooks_per_day"]]
    budget = time.time() + 60 * R.get("hooks_minutes", 8)
    watched, left = 0, []
    for o in todo:
        if time.time() > budget:      # Gemini slow/overloaded today -> stop watching, use titles for the rest
            left.append(o)
            continue
        try:
            _save(sheet, o, gemini.video_json(f"https://www.youtube.com/watch?v={o['video_id']}", WATCH_PROMPT), "yes")
            watched += 1
        except Exception as e:
            log.warning("could not watch %s (%s), will use its title", o["video_id"], str(e)[:120])
            left.append(o)
    from_titles = 0
    if left:  # one cheap text call covers all the rest
        try:
            items = [{"video_id": o["video_id"], "title": o["title"], "views": o["views"]} for o in left]
            res = gemini.ask_json(TITLES_PROMPT + jdump(items), temperature=0.3)
            by_id = {r.get("video_id"): r for r in (res if isinstance(res, list) else [])}
            for o in left:
                h = by_id.get(o["video_id"])
                if h:
                    _save(sheet, o, h, "title")
                    from_titles += 1
        except Exception as e:
            log.warning("title-based hooks failed: %s", e)  # stays pending; retried tomorrow
    log.info("hooks: %d watched, %d from titles", watched, from_titles)
    return watched + from_titles


def remake_hooks(sheet, post):
    """Hit -> new hook(s) on the same topic (remake_hooks_per_hit, default 1), queued as high-priority Ideas."""
    n = CFG["analytics"].get("remake_hooks_per_hit", 1)
    bank = sorted(sheet.rows("HookBank"), key=lambda h: -float(h["ratio"] or 0))[:15]
    prompt = f"""Our Short on "{post['topic']}" was a HIT with this hook: "{post['hook']}".
Write {n} NEW hooks for a remake of the same topic (pick the hook types most likely to beat it) from {HOOK_TYPES}.
In {LANG["name"]}, max 12 words each, must create curiosity in under 3 seconds.
Winning hooks from our niche (English and Hinglish channels; adapt ideas, don't copy) for inspiration: {[h['hook_line'] or h['onscreen_text'] for h in bank]}
Return JSON list of objects: {{"hook": "...", "hook_type": "..."}}"""
    hooks = gemini.ask_json(prompt)[:n]
    rows = sheet.rows("Ideas")
    for i, h in enumerate(hooks):
        sheet.add("Ideas", {"idea_id": f"{post['job_id']}-r{i+1}", "topic": post["topic"], "hook": h["hook"],
                            "hook_type": h.get("hook_type", ""), "source_job": post["job_id"],
                            "priority": "high", "used": "", "added": today()})
    log.info("remake: %d hooks queued for %s (ideas now %d)", len(hooks), post["job_id"], len(rows) + len(hooks))
