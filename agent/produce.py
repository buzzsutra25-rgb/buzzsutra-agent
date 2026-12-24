"""One job = script -> fact check -> video -> frame check -> Telegram preview -> Posts row."""
import json, os
from .common import WORK, log, now, today
from . import script as scriptmod, frame_check, telegram, research, images
from .common import CFG
from .slots import next_slot, taken_slots
from .video.render import render


def make(sheet, job, job_id):
    try:
        trend = research.trending_now(sheet)
    except Exception:
        trend = []
    sc, issues = scriptmod.produce(job, trend)
    images.prepare(sc, WORK, job_id)          # no picture of the result -> error -> retried later, never posted without it
    out = os.path.join(WORK, f"{job_id}.mp4")
    res = render(sc, out, stills_dir=os.path.join(WORK, f"{job_id}_stills"))
    problems = frame_check.check(res)
    ai_notes = [p[4:] for p in problems if p.startswith("AI: ")]      # Gemini's opinion on stills: a note, never a hold
    problems = [p for p in problems if not p.startswith("AI: ")]       # exact layout errors (measured): these hold
    json.dump(sc, open(os.path.join(WORK, f"{job_id}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    prompt = (sc.get("full_prompt") or "").strip()
    flags = []
    if issues:
        flags.append("⚠ FACT CHECK not fully passed: " + "; ".join(f"{i.get('claim')}: {i.get('problem')}" for i in issues)[:400])
    if problems:
        flags.append("⚠ FRAME CHECK: " + "; ".join(problems)[:300])
    if ai_notes:
        flags.append("ℹ AI frame note (posted anyway): " + "; ".join(ai_notes)[:300])
    if res["voice"] != "edge":
        flags.append("ℹ Backup voice used")
    caption = (f"🎬 {job_id}{'  🔁 REMAKE' if job.get('is_remake') else ''}\n"
               f"Topic: {job['topic']}\nHook ({job.get('hook_type')}): {job.get('hook')}\n"
               f"Title: {sc['title']}\n"
               + (f"Other titles: {' | '.join(t for t in sc.get('title_options', []) if t != sc['title'])[:300]}\n" if sc.get('title_options') else "")
               + f"Length: {res['total']:.0f}s | scenes: {len(sc['scenes'])}\n"
               + (f"📋 Prompt (YouTube: comments, Instagram: by DM): {prompt[:300]}\n" if prompt else "")
               + ("\n".join(flags) if flags else "✅ Fact check + frame check passed"))
    P = CFG["posting"]
    blocked = bool(issues or problems) and P.get("hold_flagged", True)
    auto = not P.get("require_approval", True) and not blocked
    slot = next_slot(taken_slots(sheet)) if auto else ""
    if auto:
        caption = f"🕒 Auto-posting at {slot[11:16]} ({slot[5:10]})\n" + caption
    elif not P.get("require_approval", True):
        caption = "✋ HELD for you (a check failed) — ✅ to post anyway\n" + caption
    ig_file = ""
    if P.get("instagram") and P.get("instagram_dm_prompt") and prompt:
        ig_out = os.path.join(WORK, f"{job_id}_ig.mp4")
        render(scriptmod.instagram_version(sc), ig_out)
        ig_file = telegram.send_video(ig_out, f"📸 Instagram version of {job_id} (ends with: comment AI Prompt)")
        sc["ig_caption"] = scriptmod.instagram_caption(sc.get("ig_caption") or sc["title"])
    cover_id = ""
    if res.get("cover"):
        try:
            cover_id = telegram.send_photo(res["cover"], f"🖼 Thumbnail for {job_id}: {sc.get('cover_text', '').replace('*', '')}")
        except Exception as e:
            log.warning("cover upload to Telegram failed: %s", e)
    msg_id, file_id = telegram.send_preview(job_id, out, caption, auto=auto)
    desc = sc.get("description", "") + (f"\n\n📋 Full prompt:\n{prompt}" if prompt else "")
    sheet.add("Posts", {
        "job_id": job_id, "created": now().isoformat(timespec="minutes"), "topic": job["topic"],
        "category": job.get("category", ""), "hook_type": job.get("hook_type", ""), "hook": job.get("hook", ""),
        "is_remake": job.get("is_remake", ""), "title": sc["title"],
        "description": json.dumps({"yt": desc, "tags": sc.get("tags", []), "ig": sc.get("ig_caption", ""), "prompt": prompt,
                                   "cover": cover_id, "ig_file": ig_file},
                                  ensure_ascii=False),
        "tg_message_id": msg_id, "tg_file_id": file_id, "status": "approved" if auto else "pending", "slot": slot,
        "notes": " | ".join(flags)[:500]})
    sheet.add("ContentMap", {"topic": job["topic"], "category": job.get("category", ""), "status": "Draft",
                             "job_id": job_id, "date": today(), "hook_type": job.get("hook_type", "")})
    log.info("job %s %s", job_id, f"scheduled for {slot}" if auto else "sent for approval")
    return job_id
