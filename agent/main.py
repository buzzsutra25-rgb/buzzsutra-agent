"""Entry point.  python -m agent.main daily | poll | analytics | check"""
import sys, traceback
from .common import CFG, log, today
from .sheets import Sheet
from . import research, hooks, strategy, publish, analytics, telegram, insights
from .produce import make


def daily():
    sheet = Sheet()
    notes = []
    for name, fn in (("Research", research.run), ("Hooks", hooks.run)):
        try:
            n = fn(sheet); notes.append(f"{name}: {n} new")
        except Exception as e:  # keep going: we can still make videos from what we already know
            log.error("%s failed: %s", name, traceback.format_exc())
            notes.append(f"{name} failed: {str(e)[:200]}")
    if insights.due(sheet):
        try:
            insights.report(sheet)
        except Exception as e:
            log.error("report failed: %s", traceback.format_exc()); notes.append(f"Report failed: {str(e)[:150]}")
    jobs = strategy.plan(sheet)
    telegram.send(f"🌅 Today's plan ({today()})\n" + "\n".join(notes) + "\n\n" +
                  "\n".join(f"{i+1}. {j['topic']} — {j.get('hook_type')}{' (remake)' if j.get('is_remake') else ''}"
                            for i, j in enumerate(jobs)) + "\n\nVideos coming for approval…")
    stamp = today().replace("-", "")[2:]
    failed = []
    for i, job in enumerate(jobs, 1):
        try:
            make(sheet, job, f"BZ{stamp}-{i}")
        except Exception as e:
            log.error("job %d failed: %s", i, traceback.format_exc())
            failed.append((f"BZ{stamp}-{i}", job, str(e)))
    for job_id, job, err in failed:          # Gemini overload is usually short: try once more at the end
        try:
            make(sheet, job, job_id)
            telegram.send(f"✅ {job_id} ({job['topic']}) worked on the 2nd try")
        except Exception as e:
            log.error("retry of %s failed: %s", job_id, e)
            publish.queue_retry(sheet, job_id, job)
            telegram.send(f"⏳ {job_id} ({job['topic']}) failed twice ({str(e)[:200]}). "
                          "The posting runs will try again during the day.")


def report_now():
    """On demand: research + hooks + full competitor report (no videos)."""
    sheet = Sheet()
    research.run(sheet); hooks.run(sheet); insights.report(sheet)


def samples():
    """Sends 3 voice samples + 1 test video (sample script, current settings) to Telegram. Posts nothing."""
    import json, os, tempfile, wave
    import numpy as np
    from .video import audio, render
    line = ("Sending resumes but getting zero interview calls? This free AI trick fixes it in two minutes. "
            "Step one. Open ChatGPT or Gemini. Both are free.")
    d = tempfile.mkdtemp()
    for i, v in enumerate(CFG["production"].get("sample_voices", []), 1):
        a, used = audio.speak(line, voice=v)
        p = os.path.join(d, f"{i}-{v}.wav")
        with wave.open(p, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(audio.SR)
            w.writeframes((a / (np.abs(a).max() + 1e-9) * 0.9 * 32767).astype(np.int16).tobytes())
        telegram.send_file(p, f"Voice {i}: {v}" + ("" if used == "edge" else " (Edge failed, offline voice)"))
    script = json.load(open(os.path.join(os.path.dirname(__file__), "..", "tests", "sample_script.json"), encoding="utf-8"))
    out = os.path.join(d, "sample.mp4")
    res = render.render(script, out)
    telegram.send_file(out, f"🎬 Test video with the new pacing + music ({res['total']:.0f}s, voice: {res['voice']}). "
                       "Not posted. Reply in Claude with the voice number you like.", kind="video")


def banner():
    """Draws assets/banner.html (2560x1440) and sets it as the YouTube channel banner (keeps other branding settings)."""
    import os
    from playwright.sync_api import sync_playwright
    from . import youtube
    from .common import WORK
    html = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "assets", "banner.html"))
    png = os.path.join(WORK, "banner.png")
    with sync_playwright() as p:
        b = p.chromium.launch(**({"executable_path": "/usr/bin/google-chrome"} if os.path.exists("/usr/bin/google-chrome") else {}))
        pg = b.new_page(viewport={"width": 2560, "height": 1440})
        pg.goto("file://" + html); pg.wait_for_timeout(1500)
        pg.screenshot(path=png); b.close()
    youtube.set_banner(png)
    telegram.send_file(png, "🖼 New BuzzSutra banner", kind="photo")
    telegram.send("✅ New channel banner is live: https://www.youtube.com/@BuzzSutra25")


def check():
    """Setup check: every connection, without posting anything."""
    Sheet()  # creates the tabs + headers
    print("Sheet OK, tabs ready")
    from . import gemini, youtube
    print("Gemini OK:", gemini.text("Reply with the single word OK", temperature=0)[:20])
    print("YouTube OK:", youtube.channels_info(["UC_x5XG1OV2P6uZZ5FSM9Ttw"]) and "data API reachable")
    if CFG["posting"].get("instagram"):
        from . import instagram
        from .common import env, http
        tok = instagram._token(Sheet())
        me = http("GET", f"{instagram._host(tok)}/{env('IG_USER_ID')}", params={"fields": "username", "access_token": tok}).json()
        print("Instagram OK:", me.get("username"))
        telegram.send(f"📸 Instagram connected: @{me.get('username')} — Reels will post with every Short.")
    telegram.send("✅ BuzzSutra agent connected. Setup check passed.")
    print("Telegram OK")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "daily"
    try:
        {"daily": daily, "poll": lambda: publish.run(Sheet()), "analytics": lambda: analytics.run(Sheet()),
         "report": report_now, "samples": samples, "banner": banner,
         "check": check}[cmd]()
    except Exception as e:
        log.error(traceback.format_exc())
        try:
            telegram.send(f"❗ BuzzSutra '{cmd}' run crashed: {str(e)[:500]}")
        except Exception:
            pass
        raise
