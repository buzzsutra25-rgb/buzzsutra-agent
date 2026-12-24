"""Poll Telegram for ✅/❌/🔁, give approved videos the next free slot, post when the slot arrives."""
import datetime as dt
import json, os
from .common import CFG, LANG, WORK, log, now, parse_ts
from .slots import next_slot, taken_slots
from . import telegram, youtube, instagram, ig_dm
from .produce import make

P = CFG["posting"]


def handle_callbacks(sheet):
    offset = int(sheet.get_state("tg_offset", "0") or 0)
    ups = telegram.updates(offset)
    for u in ups:
        offset = max(offset, u["update_id"] + 1)
        cq = u.get("callback_query")
        if not cq or ":" not in cq.get("data", ""):
            continue
        if str(cq["message"]["chat"]["id"]) != str(telegram.chat_id()):
            continue  # ignore anyone else pressing buttons
        action, job_id = cq["data"].split(":", 1)
        post = sheet.find("Posts", "job_id", job_id)
        if action == "stop":  # auto-post mode: cancel before the slot
            if post and post["status"] == "approved":
                sheet.update("Posts", post, {"status": "cancelled"})
                cm = sheet.find("ContentMap", "job_id", job_id)
                if cm: sheet.update("ContentMap", cm, {"status": "Cancelled"})
                telegram.answer(cq["id"], "Cancelled, it won't be posted")
                telegram.mark(post["tg_message_id"], "🛑 Cancelled")
            else:
                telegram.answer(cq["id"], "Too late or already handled")
            continue
        if not post or post["status"] != "pending":
            telegram.answer(cq["id"], "Already handled")
            continue
        cmap = sheet.find("ContentMap", "job_id", job_id)
        if action == "ok":
            slot = next_slot(taken_slots(sheet))
            sheet.update("Posts", post, {"status": "approved", "slot": slot})
            telegram.answer(cq["id"], f"Approved for {slot[11:16]}")
            telegram.mark(post["tg_message_id"], f"✅ Posting at {slot[5:10]} {slot[11:16]}")
        elif action == "no":
            sheet.update("Posts", post, {"status": "rejected"})
            if cmap: sheet.update("ContentMap", cmap, {"status": "Rejected"})
            telegram.answer(cq["id"], "Rejected"); telegram.mark(post["tg_message_id"], "❌ Rejected")
        elif action == "redo":
            sheet.update("Posts", post, {"status": "redo"})
            if cmap: sheet.update("ContentMap", cmap, {"status": "Redone"})
            telegram.answer(cq["id"], "Remaking now (~10 min)"); telegram.mark(post["tg_message_id"], "🔁 Remaking…")
            job = {"topic": post["topic"], "hook": post["hook"], "hook_type": post["hook_type"],
                   "category": post["category"], "is_remake": post["is_remake"],
                   "angle": "Fresh take: different examples and visuals than the previous draft"}
            try:
                make(sheet, job, f"{job_id}b" if not job_id.endswith("b") else job_id + "b")
            except Exception as e:
                telegram.send(f"🔁 Redo failed for {job_id}: {e}")
    sheet.set_state("tg_offset", str(offset))


def set_cover(vid, cover_file_id, job_id):
    """The cover is also the video's first frame, so the Short still opens on it if YouTube refuses the thumbnail."""
    try:
        jpg = telegram.download(cover_file_id, os.path.join(WORK, job_id + "_cover.jpg"))
        youtube.set_thumbnail(vid, jpg)
        return "🖼 Thumbnail set"
    except Exception as e:
        msg = str(e)
        hint = (" — verify the channel by phone once at https://www.youtube.com/verify, then thumbnails work"
                if "403" in msg or "forbidden" in msg.lower() or "permission" in msg.lower() else "")
        log.warning("thumbnail for %s not set: %s", vid, msg[:200])
        return f"🖼 Thumbnail not set ({msg[:120]}){hint}. The Short still opens on the cover frame."


def ig_path(post, meta, default=None):
    """Instagram gets its own version (other ending). Videos made before Dec 24 have one file for both."""
    if meta.get("ig_file"):
        return telegram.download(meta["ig_file"], os.path.join(WORK, post["job_id"] + "_ig.mp4"))
    return default or telegram.download(post["tg_file_id"], os.path.join(WORK, post["job_id"] + "_ig.mp4"))


def post_due(sheet):
    for post in sheet.rows("Posts"):
        # GitHub starts scheduled runs late and only about hourly, so a run up to `early_minutes`
        # before the slot posts it now instead of an hour late
        early = dt.timedelta(minutes=P.get("early_minutes", 30))
        if post["status"] != "approved" or not post["slot"] or parse_ts(post["slot"]) - early > now():
            continue
        meta = json.loads(post["description"] or "{}")
        path = telegram.download(post["tg_file_id"], os.path.join(WORK, post["job_id"] + "_post.mp4"))
        links, changes = [], {}
        try:
            if P["youtube"] and not post["yt_id"]:
                vid, status = youtube.upload_short(path, post["title"], meta.get("yt", ""), meta.get("tags", []))
                changes["yt_id"] = vid
                sheet.update("Posts", post, {"yt_id": vid})      # saved at once: a later error never re-uploads it
                links.append(f"YouTube: https://youtube.com/shorts/{vid}")
                if meta.get("cover"):
                    links.append(set_cover(vid, meta["cover"], post["job_id"]))
                if status != P["youtube_privacy"]:
                    links.append(f"⚠ YouTube kept it {status.upper()} (API project not audited). "
                                 f"Make it public: https://studio.youtube.com/video/{vid}/edit")
            if P["instagram"] and not post["ig_id"]:
                try:   # Instagram trouble must never stop the YouTube post
                    changes["ig_id"] = instagram.publish_reel(sheet, ig_path(post, meta, path), meta.get("ig", post["title"]),
                                                              since=_ig_since(sheet, post))
                    sheet.update("Posts", post, {"ig_id": changes["ig_id"]})
                    links.append("Instagram: posted ✅")
                except Exception as e:
                    log.error("Instagram post of %s failed: %s", post["job_id"], e)
                    links.append(f"⚠ Instagram not posted: {str(e)[:200]} (the next posting runs will try again)")
            prompt = meta.get("prompt", "")
            if P.get("comment_prompt") and prompt:
                text = LANG["comment"].format(prompt=prompt)
                yt_id = changes.get("yt_id") or post["yt_id"]
                if yt_id:
                    try:
                        youtube.post_comment(yt_id, text)
                        links.append(f"💬 Prompt commented. Pin it (1 tap): https://studio.youtube.com/video/{yt_id}/comments")
                    except Exception as e:
                        links.append(f"⚠ YouTube comment failed: {str(e)[:150]}")
                ig_id = changes.get("ig_id") or post["ig_id"]
                if ig_id and not meta.get("ig_file"):       # new videos: the prompt goes by DM instead (ig_dm.py)
                    try:
                        instagram.comment(sheet, ig_id, text); links.append("💬 Prompt commented on Instagram")
                    except Exception as e:
                        links.append(f"⚠ Instagram comment failed: {str(e)[:150]}")
            changes.update(status="posted", posted_at=now().isoformat(timespec="minutes"))
        except Exception as e:
            log.error("posting %s failed: %s", post["job_id"], e)
            fails = (post["notes"] or "").count("post error") + 1
            changes["notes"] = (post["notes"] + f" | post error: {str(e)[:150]}")[-500:]
            if fails >= MAX_POST_FAILS:    # same error every run: stop retrying (and stop the Telegram spam)
                changes["status"] = "failed"
                telegram.send(f"❗ Gave up posting {post['job_id']} after {fails} tries:\n{str(e)[:400]}")
            elif fails == 1:
                telegram.send(f"❗ Posting {post['job_id']} failed, will retry next run:\n{str(e)[:500]}")
        sheet.update("Posts", post, changes)
        if changes.get("status") == "posted":
            cmap = sheet.find("ContentMap", "job_id", post["job_id"])
            if cmap: sheet.update("ContentMap", cmap, {"status": "Made"})
            telegram.send(f"🚀 Posted {post['job_id']} — {post['title']}\n" + "\n".join(links))


def _ig_since(sheet, post):
    """None on the first Instagram try of a video; on any later try, when the first one started
    (publish_reel then checks the account before uploading again)."""
    tried = json.loads(sheet.get_state("ig_tried", "{}") or "{}")
    first = tried.get(post["job_id"])
    if not first:
        tried = {k: v for k, v in tried.items() if (now() - parse_ts(v)).days < 3}
        tried[post["job_id"]] = now().isoformat(timespec="minutes")
        sheet.set_state("ig_tried", json.dumps(tried))
        return None
    return parse_ts(first) - dt.timedelta(minutes=5)


MAX_POST_FAILS = 3
IG_RETRY_KEY = "ig_retries"
IG_MAX_TRIES = 3            # 1 at posting time + 2 later runs
IG_RETRY_HOURS = 24


def retry_instagram(sheet):
    """A Short that went out on YouTube but not on Instagram: try the Reel again (one per run, for a day)."""
    if not P["instagram"]:
        return
    tries = json.loads(sheet.get_state(IG_RETRY_KEY, "{}") or "{}")
    for post in sheet.rows("Posts"):
        posted = parse_ts(post.get("posted_at"))
        if post["status"] != "posted" or post["ig_id"] or not posted or (now() - posted).total_seconds() > IG_RETRY_HOURS * 3600:
            continue
        n = tries.get(post["job_id"], 1)
        if n >= IG_MAX_TRIES:
            continue
        meta = json.loads(post["description"] or "{}")
        tries[post["job_id"]] = n + 1
        sheet.set_state(IG_RETRY_KEY, json.dumps(tries))
        try:
            path = ig_path(post, meta)
            ig_id = instagram.publish_reel(sheet, path, meta.get("ig", post["title"]), since=posted - dt.timedelta(minutes=30))
            sheet.update("Posts", post, {"ig_id": ig_id})
            msg = f"📸 Instagram Reel for {post['job_id']} posted on retry ✅"
            if P.get("comment_prompt") and meta.get("prompt") and not meta.get("ig_file"):
                try:
                    instagram.comment(sheet, ig_id, LANG["comment"].format(prompt=meta["prompt"]))
                except Exception as e:
                    msg += f"\n⚠ Instagram comment failed: {str(e)[:150]}"
            telegram.send(msg)
        except Exception as e:
            log.error("Instagram retry of %s failed: %s", post["job_id"], e)
            if n + 1 >= IG_MAX_TRIES:
                telegram.send(f"❗ Gave up on the Instagram Reel for {post['job_id']}: {str(e)[:250]}")
        return   # one upload per run


def auto_approve(sheet):
    """Auto-post mode: anything still pending that passed the checks gets a slot (e.g. made before the switch)."""
    if P.get("require_approval", True):
        return
    for post in sheet.rows("Posts"):
        if post["status"] == "pending" and not (P.get("hold_flagged", True) and "⚠" in (post["notes"] or "")):
            slot = next_slot(taken_slots(sheet))
            sheet.update("Posts", post, {"status": "approved", "slot": slot})
            telegram.mark(post["tg_message_id"], f"🕒 Auto-posting {slot[5:10]} {slot[11:16]}")


RETRY_KEY = "retry_jobs"
MAX_TRIES = 4          # 2 in the daily run + up to 2 in posting runs
HOLD_DAYS = 2          # held videos nobody approved are dropped after this (old news by then)


def queue_retry(sheet, job_id, job, tries=2):
    q = [r for r in json.loads(sheet.get_state(RETRY_KEY, "[]") or "[]") if r["job_id"] != job_id]
    q.append({"job_id": job_id, "job": job, "tries": tries, "date": now().strftime("%Y-%m-%d")})
    sheet.set_state(RETRY_KEY, json.dumps(q, ensure_ascii=False))


def retry_failed(sheet):
    """One failed video per posting run (making one takes ~10 min). Only today's; given up after MAX_TRIES."""
    q = json.loads(sheet.get_state(RETRY_KEY, "[]") or "[]")
    today_ = now().strftime("%Y-%m-%d")
    q = [r for r in q if r["date"] == today_ and r["tries"] < MAX_TRIES]
    if not q:
        if sheet.get_state(RETRY_KEY, "[]") not in ("", "[]"):
            sheet.set_state(RETRY_KEY, "[]")
        return
    r = q[0]
    try:
        make(sheet, r["job"], r["job_id"])
        q = q[1:]
        telegram.send(f"✅ {r['job_id']} ({r['job']['topic']}) made on retry")
    except Exception as e:
        r["tries"] += 1
        log.error("retry of %s failed: %s", r["job_id"], e)
        if r["tries"] >= MAX_TRIES:
            q = q[1:]
            telegram.send(f"❗ Gave up on {r['job_id']} ({r['job']['topic']}) after {MAX_TRIES} tries: {str(e)[:200]}")
    sheet.set_state(RETRY_KEY, json.dumps(q, ensure_ascii=False))


def expire_held(sheet):
    """Videos held for approval (a check failed) that nobody approved within HOLD_DAYS are dropped."""
    for post in sheet.rows("Posts"):
        made = parse_ts(post.get("created"))
        if post["status"] == "pending" and made and (now() - made).days >= HOLD_DAYS:
            sheet.update("Posts", post, {"status": "expired"})
            cm = sheet.find("ContentMap", "job_id", post["job_id"])
            if cm: sheet.update("ContentMap", cm, {"status": "Expired"})
            telegram.mark(post["tg_message_id"], "⌛ Expired (not approved in time)")
            log.info("expired held video %s", post["job_id"])


def run(sheet):
    handle_callbacks(sheet)
    expire_held(sheet)
    auto_approve(sheet)
    post_due(sheet)
    retry_instagram(sheet)
    try:
        ig_dm.run(sheet)
    except Exception as e:                    # DM trouble must never stop the posting run
        log.error("Instagram DMs failed: %s", e)
    retry_failed(sheet)
