"""Analytics agent (3 days after posting) + Lesson agent + daily Telegram report."""
import datetime as dt, statistics
from collections import Counter
from .common import CFG, log, now, today, parse_ts
from . import youtube, instagram, gemini, telegram, hooks

A = CFG["analytics"]


def verdict(views, baseline_views):
    """Pure function (unit-tested). Returns (ratio, verdict). A hit also needs `hit_min_views` real views:
    with a tiny median (15 views), 30 views is 2x but not a hit worth remaking."""
    if len(baseline_views) < A["min_posts_for_baseline"]:
        return "", "early"
    med = statistics.median(baseline_views) or 1
    r = round(views / med, 2)
    if r >= A["hit_ratio"]:
        return r, ("hit" if views >= A.get("hit_min_views", 0) else "normal")
    if r <= A["flop_ratio"]:
        return r, "flop"
    return r, "normal"


def lesson(sheet, post, stats):
    hits = [p for p in sheet.rows("Posts") if p["verdict"] == "hit"][-5:]
    prompt = f"""A Short on our AI-tools channel FLOPPED ({stats.get('ratio')}x our median views).
Topic: {post['topic']} | Hook ({post['hook_type']}): {post['hook']} | Title: {post['title']}
Average % viewed: {stats.get('yt_avg_view_pct')} | likes {stats.get('yt_likes')} | shares {stats.get('yt_shares')}
Our recent hits for contrast: {[{'topic': h['topic'], 'hook': h['hook'], 'type': h['hook_type']} for h in hits]}
Write ONE specific, actionable lesson for future videos (max 20 words), e.g. "Question hooks beat list hooks for you."
Return JSON: {{"lesson": "...", "evidence": "one short line of the data behind it"}}"""
    r = gemini.as_dict(gemini.ask_json(prompt, temperature=0.3))
    sheet.add("Lessons", {"date": today(), "job_id": post["job_id"], "lesson": r["lesson"], "evidence": r.get("evidence", "")})
    return r["lesson"]


def check_posts(sheet):
    posts = sheet.rows("Posts")
    done = [p for p in posts if p["checked_at"] and p["yt_views"]]
    lines = []
    for p in posts:
        if p["status"] != "posted" or p["checked_at"] or not p["posted_at"]:
            continue
        posted = parse_ts(p["posted_at"])
        if now() - posted < dt.timedelta(hours=A["check_after_hours"]):
            continue
        stats = {}
        if p["yt_id"]:
            try:
                stats.update(youtube.video_stats(p["yt_id"], posted.strftime("%Y-%m-%d"), today()))
            except Exception as e:
                log.warning("analytics API failed for %s: %s", p["yt_id"], e)
            if not stats.get("yt_views"):
                stats["yt_views"] = youtube.public_views(p["yt_id"])
        if p["ig_id"]:
            stats.update(instagram.reel_stats(sheet, p["ig_id"]))
        views = int(stats.get("yt_views") or 0) + int(stats.get("ig_views") or 0)
        base = [int(x["yt_views"] or 0) + int(x["ig_views"] or 0) for x in done]
        ratio, v = verdict(views, base)
        stats.update(ratio=ratio, verdict=v, checked_at=now().isoformat(timespec="minutes"))
        sheet.update("Posts", p, stats)
        cmap = sheet.find("ContentMap", "job_id", p["job_id"])
        if cmap:
            sheet.update("ContentMap", cmap, {"verdict": v, "ratio": ratio})
        note = ""
        if v == "hit":
            if p.get("is_remake") == "yes":
                note = " (already a remake, not remade again)"
            else:
                hooks.remake_hooks(sheet, p); note = " → queued for one remake"
        elif v == "flop":
            note = f" → lesson: {lesson(sheet, p, stats)}"
        lines.append(f"{'🔥' if v == 'hit' else '🥶' if v == 'flop' else '•'} {p['title'][:50]}: "
                     f"{views:,} views ({ratio or '-'}x, {v}), avg viewed {stats.get('yt_avg_view_pct', '-')}%{note}")
        done.append({**p, **stats})
    return lines


def report(sheet, check_lines):
    posts = sheet.rows("Posts")
    pend = [p for p in posts if p["status"] == "pending"]
    appr = [p for p in posts if p["status"] == "approved"]
    posted = [p for p in posts if p["status"] == "posted"]
    checked = [p for p in posts if p["checked_at"] and p["yt_views"]]
    tot = sum(int(p["yt_views"] or 0) + int(p["ig_views"] or 0) for p in checked)
    best = max(checked, key=lambda p: int(p["yt_views"] or 0), default=None)
    outl = [o for o in sheet.rows("Outliers") if o["found_on"] == today()]
    hook_wins = Counter(p["hook_type"] for p in checked if p["verdict"] == "hit")
    lessons = [l["lesson"] for l in sheet.rows("Lessons")][-3:]
    msg = [f"📊 BuzzSutra daily report — {today()}",
           f"Posted so far: {len(posted)} | waiting for you: {len(pend)} | scheduled: {len(appr)}",
           f"Views from 3-day checks: {tot:,}" + (f" | best: {best['title'][:40]} ({int(best['yt_views']):,})" if best else ""),
           f"New niche outliers found today: {len(outl)}"]
    if check_lines:
        msg += ["", "3-day results:"] + check_lines
    if hook_wins:
        msg.append("Winning hook types: " + ", ".join(f"{k} ×{v}" for k, v in hook_wins.most_common(3)))
    if lessons:
        msg += ["", "Latest lessons:"] + [f"• {l}" for l in lessons]
    if pend:
        msg.append(f"\n👉 {len(pend)} video(s) need your ✅ above.")
    telegram.send("\n".join(msg))


def run(sheet):
    lines = check_posts(sheet)
    report(sheet, lines)
