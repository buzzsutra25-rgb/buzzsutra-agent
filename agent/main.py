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
    for i, job in enumerate(jobs, 1):
        try:
            make(sheet, job, f"BZ{stamp}-{i}")
        except Exception as e:
            log.error("job %d failed: %s", i, traceback.format_exc())
            telegram.send(f"❗ Video {i} ({job['topic']}) failed: {str(e)[:400]}")


def report_now():
    """On demand: research + hooks + full competitor report (no videos)."""
    sheet = Sheet()
    research.run(sheet); hooks.run(sheet); insights.report(sheet)


def check():
    """Setup check: every connection, without posting anything."""
    Sheet()  # creates the tabs + headers
    print("Sheet OK, tabs ready")
    from . import gemini, youtube
    print("Gemini OK:", gemini.text("Reply with the single word OK", temperature=0)[:20])
    print("YouTube OK:", youtube.channels_info(["UC_x5XG1OV2P6uZZ5FSM9Ttw"]) and "data API reachable")
    telegram.send("✅ BuzzSutra agent connected. Setup check passed.")
    print("Telegram OK")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "daily"
    try:
        {"daily": daily, "poll": lambda: publish.run(Sheet()), "analytics": lambda: analytics.run(Sheet()),
         "report": report_now,
         "check": check}[cmd]()
    except Exception as e:
        log.error(traceback.format_exc())
        try:
            telegram.send(f"❗ BuzzSutra '{cmd}' run crashed: {str(e)[:500]}")
        except Exception:
            pass
        raise
