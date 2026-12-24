"""Script JSON -> 1080x1920 MP4. Headless Chrome draws each frame of template.html, FFmpeg encodes.
Run alone for a test:  python -m agent.video.render tests/sample_script.json out.mp4"""
import json, os, pathlib, shutil, subprocess, sys, tempfile
from playwright.sync_api import sync_playwright
from ..common import CFG, LANG, log
from . import audio

HERE = os.path.dirname(os.path.abspath(__file__))
FPS = 30
COVER_SECONDS = 0.4   # the thumbnail cover is the first frame(s) of every Short


def _chrome():
    for p in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"):
        if os.path.exists(p):
            return p
    return None  # use Playwright's bundled Chromium


def render(script, out_mp4, stills_dir=None, stills_only=False):
    """Returns dict(total, voice, layout_problems, stills)."""
    scenes = [dict(s) for s in script["scenes"]]
    work = tempfile.mkdtemp(prefix="bz_")
    wav = os.path.join(work, "mix.wav")
    cover = str(script.get("cover_text") or "").strip()
    lead = COVER_SECONDS if cover else 0.0
    total, voice = audio.build(scenes, wav, lead=lead)
    name = CFG["channel"]["name"]
    brand = [name[:4], name[4:]] if len(name) > 4 else [name, ""]
    pic = script.get("images")
    if pic:                                   # AI picture of the result (images.py) -> file links the page can open
        link = lambda p: pathlib.Path(os.path.abspath(p)).as_uri() if p else ""
        answer = next((s.get("answer") for s in scenes if s["type"] == "chat"), "") if pic["kind"] == "text" else ""
        answer = answer if len(answer) <= 130 else answer[:127].rsplit(" ", 1)[0] + "..."
        pic = {**pic, "after": link(pic["after"]), "before": link(pic["before"]), "result_text": answer}
    data = {"images": pic, "brand": brand, "total": total, "scenes": scenes,
            "cover": {"text": cover, "emoji": script.get("cover_emoji") or "", "until": lead} if cover else None,
            "labels": {k: LANG[k] for k in ("copy", "prompt_title", "comment_hint", "before", "after", "chat", "result", "ai_example")}}
    html = open(os.path.join(HERE, "template.html"), encoding="utf-8").read().replace(
        "__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    page_path = os.path.join(HERE, f"_page_{os.getpid()}.html")  # next to fonts/
    open(page_path, "w", encoding="utf-8").write(html)
    stills = []
    try:
        with sync_playwright() as p:
            kw = {"executable_path": _chrome()} if _chrome() else {}
            b = p.chromium.launch(**kw)
            pg = b.new_page(viewport={"width": 1080, "height": 1920})
            pg.goto("file://" + page_path)
            pg.wait_for_timeout(800)
            if pg.evaluate("[...document.images].some(i => !i.complete || !i.naturalWidth)"):
                raise RuntimeError("an AI picture did not load")
            problems = pg.evaluate("layoutCheck()")
            cover_jpg = None
            if cover:
                pg.evaluate("render(0)")
                cover_jpg = os.path.splitext(out_mp4)[0] + "_cover.jpg"
                pg.screenshot(path=cover_jpg, type="jpeg", quality=88)
                stills.append(cover_jpg)
            if stills_dir:
                os.makedirs(stills_dir, exist_ok=True)
                for i, s in enumerate(scenes):
                    t = s["start"] + (s["end"] - s["start"]) * 0.85
                    pg.evaluate(f"render({t})")
                    f = os.path.join(stills_dir, f"scene{i + 1}.jpg")
                    pg.screenshot(path=f, type="jpeg", quality=80)
                    stills.append(f)
            if stills_only:
                b.close()
                return {"total": total, "voice": voice, "layout_problems": problems, "stills": stills, "cover": cover_jpg}
            n = int(total * FPS)
            ff = subprocess.Popen(
                ["ffmpeg", "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(FPS), "-i", "-",
                 "-i", wav, "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out_mp4],
                stdin=subprocess.PIPE)
            for i in range(n):
                pg.evaluate(f"render({i / FPS})")
                ff.stdin.write(pg.screenshot(type="jpeg", quality=90))
            ff.stdin.close()
            if ff.wait() != 0:
                raise RuntimeError("ffmpeg failed")
            b.close()
    finally:
        os.remove(page_path)
        shutil.rmtree(work, ignore_errors=True)
    log.info("rendered %s (%.1fs, voice=%s, layout problems=%d)", out_mp4, total, voice, len(problems))
    return {"total": total, "voice": voice, "layout_problems": problems, "stills": stills, "cover": cover_jpg}


if __name__ == "__main__":
    s = json.load(open(sys.argv[1], encoding="utf-8"))
    res = render(s, sys.argv[2], stills_dir=sys.argv[3] if len(sys.argv) > 3 else None)
    print(json.dumps(res, indent=1))
