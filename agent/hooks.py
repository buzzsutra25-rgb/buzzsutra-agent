"""Hook agent: watches each outlier Short and saves how it starts into the HookBank.
Also writes fresh hooks for remaking our own hits."""
from .common import CFG, LANG, log, today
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


def run(sheet):
    pending = [o for o in sheet.rows("Outliers") if not o["hook_done"]]
    pending.sort(key=lambda o: -float(o["ratio"] or 0))
    # round-robin across channels so every competitor gets analysed, best outliers first
    by_ch = {}
    for o in pending:
        by_ch.setdefault(o["channel_id"], []).append(o)
    order = []
    while any(by_ch.values()):
        for ch in list(by_ch):
            if by_ch[ch]:
                order.append(by_ch[ch].pop(0))
    done = 0
    for o in order[: CFG["research"]["hooks_per_day"]]:
        url = f"https://www.youtube.com/watch?v={o['video_id']}"
        try:
            h = gemini.video_json(url, WATCH_PROMPT)
            sheet.add("HookBank", {"video_id": o["video_id"], "ratio": o["ratio"], "added": today(),
                                   **{k: h.get(k, "") for k in
                                      ("hook_line", "onscreen_text", "hook_type", "topic", "why_it_works")}})
            sheet.update("Outliers", o, {"hook_done": "yes"})
            done += 1
        except Exception as e:
            log.warning("hook analysis failed for %s: %s", o["video_id"], e)
            sheet.update("Outliers", o, {"hook_done": "error"})
    log.info("hooks: %d saved", done)
    return done


def remake_hooks(sheet, post):
    """Hit -> 3 new hooks on the same topic, queued as high-priority Ideas."""
    bank = sorted(sheet.rows("HookBank"), key=lambda h: -float(h["ratio"] or 0))[:15]
    prompt = f"""Our Short on "{post['topic']}" was a HIT with this hook: "{post['hook']}".
Write 3 NEW hooks for a remake of the same topic, each a different hook type from {HOOK_TYPES}.
In {LANG["name"]}, max 12 words each, must create curiosity in under 3 seconds.
Winning hooks from our niche (English and Hinglish channels; adapt ideas, don't copy) for inspiration: {[h['hook_line'] or h['onscreen_text'] for h in bank]}
Return JSON list of objects: {{"hook": "...", "hook_type": "..."}}"""
    hooks = gemini.ask_json(prompt)[:3]
    rows = sheet.rows("Ideas")
    for i, h in enumerate(hooks):
        sheet.add("Ideas", {"idea_id": f"{post['job_id']}-r{i+1}", "topic": post["topic"], "hook": h["hook"],
                            "hook_type": h.get("hook_type", ""), "source_job": post["job_id"],
                            "priority": "high", "used": "", "added": today()})
    log.info("remake: %d hooks queued for %s (ideas now %d)", len(hooks), post["job_id"], len(rows) + len(hooks))
