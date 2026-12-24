"""Offline end-to-end test of the whole loop with fake Google/Telegram/Gemini.  python -m pytest tests -q"""
import copy, datetime as dt, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
from agent import sheets as sheetsmod, youtube, research, hooks, strategy, publish, analytics, script, produce, gemini, telegram, common, main, slots


class FakeSheet:
    def __init__(self):
        self.t = {k: [] for k in sheetsmod.TABLES}

    def rows(self, tab):
        return [dict(r, _row=i) for i, r in enumerate(self.t[tab])]

    def add(self, tab, items):
        for it in ([items] if isinstance(items, dict) else items):
            self.t[tab].append({h: str(it.get(h, "")) for h in sheetsmod.TABLES[tab]})

    def update(self, tab, row, ch):
        row.update(ch)
        self.t[tab][row["_row"]] = {h: str(row.get(h, "")) for h in sheetsmod.TABLES[tab]}

    def find(self, tab, k, v):
        return next((r for r in self.rows(tab) if r[k] == str(v)), None)

    def get_state(self, k, d=""):
        r = self.find("State", "key", k); return r["value"] if r else d

    def set_state(self, k, v):
        r = self.find("State", "key", k)
        self.update("State", r, {"value": v}) if r else self.add("State", {"key": k, "value": v})


SAMPLE = json.load(open(os.path.join(os.path.dirname(__file__), "sample_script.json"), encoding="utf-8"))


def fake_ask_json(prompt, search=False, **k):
    if "content strategist" in prompt:
        fake_ask_json.tn += 3
        return [{"topic": f"Topic idea{fake_ask_json.tn + i}", "category": "jobs", "hook": f"Hook {i}", "hook_type": "Question",
                 "angle": "x", "reference_video_id": ""} for i in range(3)]
    if "result-first 15-20 second Shorts" in prompt:
        return copy.deepcopy(SAMPLE)
    if "fact-checker" in prompt:
        fake_ask_json.fc += 1
        return {"pass": fake_ask_json.fc % 2 == 0, "issues": [{"claim": "c", "problem": "p", "fix": "f"}], "sources": ["https://x.com"]}
    if "NEW hooks for a remake" in prompt:
        return [{"hook": f"New hook {i}", "hook_type": "Story"} for i in range(3)]
    if "specific competitor report" in prompt:
        return {"per_channel": [{"channel": "TUC0", "summary": "Does X."}], "what_works": ["Question hooks 3x"],
                "hook_formulas": ["Kya aap [x] jaante ho?"], "avoid": ["long intros"], "ideas": ["Resume — hook"]}
    if "These are viral YouTube Shorts" in prompt:
        items = json.loads(prompt[prompt.index("Videos: ") + 8:])
        return [{"video_id": i["video_id"], "hook_line": i["title"], "onscreen_text": i["title"], "hook_type": "List",
                 "topic": "t", "why_it_works": "w"} for i in items]
    if "You judge YouTube Shorts titles" in prompt:
        return {"scores": [], "best": 1}
    if "FLOPPED" in prompt:
        return {"lesson": "Question hooks beat list hooks for you.", "evidence": "0.3x"}
    raise AssertionError(prompt[:80])


fake_ask_json.fc = 0
fake_ask_json.tn = 0


@pytest.fixture
def env(monkeypatch, tmp_path):
    clock = {"now": dt.datetime(2026, 12, 1, 6, 0, tzinfo=common.TZ)}
    for m in (common, research, publish, analytics, produce, slots):
        monkeypatch.setattr(m, "now", lambda: clock["now"], raising=False)
    monkeypatch.setattr(common, "today", lambda: clock["now"].strftime("%Y-%m-%d"))
    for m in (research, hooks, strategy, analytics, produce, main):
        monkeypatch.setattr(m, "today", lambda: clock["now"].strftime("%Y-%m-%d"), raising=False)
    monkeypatch.setattr(gemini, "ask_json", fake_ask_json)
    monkeypatch.setattr(gemini, "text", lambda p, **k: "Grew sales 32% in 12 months.")
    monkeypatch.setattr(gemini, "video_json", lambda url, p: {"hook_line": "Kya aapko pata hai?", "onscreen_text": "WAIT",
                                                              "hook_type": "Question", "topic": "AI resume", "why_it_works": "curiosity"})
    monkeypatch.setattr(gemini, "images_json", lambda paths, p: {"ok": True, "problems": []})
    # YouTube
    monkeypatch.setattr(youtube, "search_short_channels", lambda q, a, lang="en": {f"UC{lang}{i}": f"Chan{i}" for i in range(4)})
    monkeypatch.setattr(youtube, "channel_by_handle", lambda h: "UChandle")
    monkeypatch.setattr(youtube, "search_trending", lambda q, a, lang="en": [f"tr{lang}{q.replace(' ', '_')}{i}" for i in range(3)])
    comments = []
    monkeypatch.setattr(youtube, "post_comment", lambda vid, text: comments.append((vid, text)) or "c1")
    monkeypatch.setattr(youtube, "channels_info", lambda ids: {i: {"title": "T" + i, "subscribers": 50000, "uploads": "UU" + i} for i in ids})
    monkeypatch.setattr(youtube, "recent_videos", lambda pl, limit=50: [f"{pl}v{j}" for j in range(30)])

    def vinfo(ids):
        out = []
        for j, v in enumerate(ids):
            if v.startswith("tr"):   # trending search results: i=0 big AI Short, i=1 too small, i=2 not about AI
                i = int(v[-1])
                out.append({"video_id": v, "channel_id": "ch" + v, "channel": "Chan " + v, "text": "",
                            "title": "Cricket highlights today" if i == 2 else "Fix bad audio with AI " + v,
                            "published": "2026-11-29T06:00:00+05:30", "seconds": 35,
                            "views": 20000 if i == 1 else 400000, "likes": 0, "comments": 0})
                continue
            out.append({"video_id": v, "channel_id": "c", "channel": "", "text": "",
                        "title": ("DD News bulletin " if v.startswith("UUUCoff") else "Free AI tool ") + v, "published": "2026-11-25T00:00:00Z", "seconds": 40,
                        "views": 500000 if v.endswith("v3") else 10000 + j, "likes": 0, "comments": 0})
        return out
    monkeypatch.setattr(youtube, "videos_info", vinfo)
    uploads = []
    monkeypatch.setattr(youtube, "upload_short", lambda p, t, d, tags: (uploads.append(t) or f"yt{len(uploads)}", "public"))
    views = {}
    monkeypatch.setattr(youtube, "video_stats", lambda vid, a, b: {"yt_views": views.get(vid, 1000), "yt_avg_view_pct": 70,
                                                                   "yt_likes": 1, "yt_shares": 0, "yt_subs": 0})
    # render + telegram
    def fake_render(sc, out, stills_dir=None):
        open(out, "wb").write(b"mp4"); cv = out + "_cover.jpg"; open(cv, "wb").write(b"jpg")
        return {"total": 38, "voice": "edge", "layout_problems": [], "stills": [], "cover": cv}
    monkeypatch.setattr(produce, "render", fake_render)
    monkeypatch.setattr(produce.images, "prepare", lambda sc, d, j: sc.update(images={"kind": "photo", "after": "a.jpg", "before": "b.jpg", "effect": "none"}))
    monkeypatch.setattr(telegram, "send_video", lambda p, c="": "vid_" + os.path.basename(p))
    monkeypatch.setitem(common.CFG["production"], "videos_per_day", 3)          # the loop tests use 3 a day
    monkeypatch.setitem(common.CFG["posting"], "slots", ["12:30", "18:30", "21:00"])
    monkeypatch.setattr(publish.ig_dm, "run", lambda s: 0)
    sent, cbs = [], []
    monkeypatch.setattr(telegram, "send", lambda t: sent.append(t))
    previews = []
    monkeypatch.setattr(telegram, "send_photo", lambda p, c="": "photo_" + os.path.basename(p))
    thumbs = []
    monkeypatch.setattr(youtube, "set_thumbnail", lambda vid, p: thumbs.append(vid))
    monkeypatch.setattr(telegram, "send_preview", lambda j, p, c, auto=False: (previews.append((j, c, auto)) or len(previews) + 100, "file_" + j))
    monkeypatch.setattr(telegram, "updates", lambda off: [u for u in cbs if u["update_id"] >= off])
    monkeypatch.setattr(telegram, "answer", lambda *a: None)
    monkeypatch.setattr(telegram, "mark", lambda *a: None)
    monkeypatch.setattr(telegram, "chat_id", lambda: "42")
    monkeypatch.setattr(telegram, "download", lambda fid, dest: (open(dest, "wb").write(b"x"), dest)[1])
    sh = FakeSheet()
    monkeypatch.setattr(main, "Sheet", lambda: sh)
    monkeypatch.setitem(common.CFG["posting"], "require_approval", True)   # each test sets the mode it checks
    return dict(sheet=sh, clock=clock, sent=sent, cbs=cbs, uploads=uploads, views=views, comments=comments, previews=previews, thumbs=thumbs)


def press(e, action, job, uid):
    e["cbs"].append({"update_id": uid, "callback_query": {"id": "c", "data": f"{action}:{job}", "message": {"chat": {"id": 42}}}})


def test_relevance():
    from agent.research import relevance
    assert relevance(["Best AI tools", "ChatGPT trick", "Cricket score", "Gemini hack"]) == 0.75
    assert relevance(["Breaking news", "Weather today"]) == 0.0
    assert relevance(["एआई से resume"]) == 1.0


def test_off_topic_channel_dropped(env):
    sh = env["sheet"]
    sh.add("Channels", {"channel_id": "UCoff", "lang": "en", "source": "search"})
    research.scan(sh)
    assert sh.find("Channels", "channel_id", "UCoff")["source"] == "off-topic"
    assert not [o for o in sh.rows("Outliers") if o["video_id"].startswith("UUUCoff")]


def test_hooks_fall_back_to_titles_when_video_fails(env, monkeypatch):
    sh = env["sheet"]
    for i in range(3):
        sh.add("Outliers", {"video_id": f"v{i}", "channel_id": f"c{i}", "title": f"Viral title {i}", "views": "100000", "ratio": "5"})
    def boom(url, p):
        if url.endswith("v1"): raise RuntimeError("503 overloaded")
        return {"hook_line": "watched", "hook_type": "Question"}
    monkeypatch.setattr(gemini, "video_json", boom)
    assert hooks.run(sh) == 3
    done = {o["video_id"]: o["hook_done"] for o in sh.rows("Outliers")}
    assert done == {"v0": "yes", "v1": "title", "v2": "yes"}
    assert sh.find("HookBank", "video_id", "v1")["hook_line"] == "Viral title 1"


class _R:
    def __init__(s, code, text): s.status_code, s.text = code, text
    def json(s): return json.loads(s.text)
    def raise_for_status(s): pass


OK_BODY = '{"candidates":[{"content":{"parts":[{"text":"OK"}]}}]}'


@pytest.fixture
def gem(monkeypatch):
    os.environ["GEMINI_API_KEY"] = "AQ.test"
    gemini._available.clear(); gemini._exhausted.clear()
    monkeypatch.setattr(gemini.requests, "get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    slept = []
    monkeypatch.setattr(gemini.time, "sleep", lambda s: slept.append(s))
    calls = []
    def use(fn):
        def post(url, headers=None, json=None, timeout=None):
            m = url.split("/models/")[1].split(":")[0]; calls.append(m); return fn(m)
        monkeypatch.setattr(gemini.requests, "post", post)
    yield use, calls, slept
    gemini._available.clear(); gemini._exhausted.clear()


def test_gemini_daily_quota_switches_model_without_sleeping(gem):
    use, calls, slept = gem
    use(lambda m: _R(429, '{"retryDelay": "38495s"}') if m == "gemini-3.5-flash-lite" else _R(200, OK_BODY))
    assert gemini.text("hi") == "OK"
    assert calls == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"] and slept == []
    gemini.text("again")                                  # exhausted model is skipped for the rest of the run
    assert calls[-1] == "gemini-3.1-flash-lite" and calls.count("gemini-3.5-flash-lite") == 1


def test_gemini_overloaded_rotates(gem):
    use, calls, slept = gem
    use(lambda m: _R(503, "{}") if m == "gemini-3.5-flash-lite" else _R(200, OK_BODY))
    assert gemini.text("hi") == "OK"
    assert calls == ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]


def test_gemini_all_quota_gone_gives_clear_error(gem):
    use, calls, slept = gem
    use(lambda m: _R(429, '{"retryDelay": "40000s"}'))
    with pytest.raises(RuntimeError, match="out of free quota"):
        gemini.text("hi")


def test_gemini_resolves_real_model_ids(monkeypatch, gem):
    body = json.dumps({"models": [{"name": "models/gemini-3.5-flash-lite-preview-11-2026", "supportedGenerationMethods": ["generateContent"]},
                                  {"name": "models/gemini-3.6-flash", "supportedGenerationMethods": ["generateContent"]}]})
    monkeypatch.setattr(gemini.requests, "get", lambda *a, **k: _R(200, body))
    assert gemini.resolve("bulk") == ["gemini-3.5-flash-lite-preview-11-2026", "gemini-3.6-flash"]


def test_outlier_math():
    vids = [{"views": v} for v in [100, 120, 90, 110, 1000, 105]]
    med, outs = youtube.find_outliers(vids, 3, 0)
    assert med == 107 and len(outs) == 1 and outs[0]["ratio"] == 9.3


def test_verdict():
    assert analytics.verdict(100, [1, 2])[1] == "early"
    assert analytics.verdict(300, [100] * 5) == (3.0, "hit")
    assert analytics.verdict(45, [15] * 5) == (3.0, "normal")                  # 3x a tiny median is not a hit
    assert analytics.verdict(40, [100] * 5) == (0.4, "flop")
    assert analytics.verdict(100, [100] * 5) == (1.0, "normal")


def test_full_loop(env):
    sh, clock = env["sheet"], env["clock"]
    main.daily()
    langs = [c["lang"] for c in sh.rows("Channels")]
    assert langs.count("hi") == 6 and langs.count("en") == 4                   # 3 Hinglish seeds + 3 found; 4 English found
    assert len(sh.t["Outliers"]) == 10 + 6 and len(sh.t["HookBank"]) == 12  # 10 channel outliers + 6 trending; 12 hooks/day
    assert "[Hinglish/Hindi]" in next(m for m in env["sent"] if "COMPETITOR REPORT" in m)
    assert any("COMPETITOR REPORT" in m for m in env["sent"]) and sh.rows("Insights")[-1]["channel"] == "== OVERALL =="
    posts = sh.rows("Posts"); assert [p["status"] for p in posts] == ["pending"] * 3
    assert any("Today's plan" in m for m in env["sent"])
    assert posts[0]["notes"] == ""                                             # passed fact check on round 2
    # approve 1, reject 1, redo 1
    press(env, "ok", posts[0]["job_id"], 1); press(env, "no", posts[1]["job_id"], 2); press(env, "redo", posts[2]["job_id"], 3)
    publish.run(sh)
    st = {p["job_id"]: p for p in sh.rows("Posts")}
    assert st[posts[0]["job_id"]]["status"] == "approved" and st[posts[0]["job_id"]]["slot"][11:16] == "12:30"
    assert st[posts[1]["job_id"]]["status"] == "rejected"
    assert st[posts[2]["job_id"]]["status"] == "redo" and (posts[2]["job_id"] + "b") in st
    publish.run(sh); assert env["uploads"] == []                               # slot not reached, callbacks not replayed
    clock["now"] = clock["now"].replace(hour=12, minute=31)
    publish.run(sh)
    p0 = sh.find("Posts", "job_id", posts[0]["job_id"])
    assert p0["status"] == "posted" and p0["yt_id"] == "yt1"
    assert env["comments"] and env["comments"][0][0] == "yt1" and "3D cartoon space hero" in env["comments"][0][1] and "Full prompt" in env["comments"][0][1]
    assert "Full prompt" in json.loads(p0["description"])["yt"]
    assert sh.find("ContentMap", "job_id", posts[0]["job_id"])["status"] == "Made"
    # build a baseline of 5 checked posts, then a hit and a flop
    for i in range(5):
        sh.add("Posts", {"job_id": f"old{i}", "status": "posted", "checked_at": "x", "yt_views": "1000"})
    clock["now"] += dt.timedelta(hours=73)
    env["views"]["yt1"] = 5000
    analytics.run(sh)
    p0 = sh.find("Posts", "job_id", posts[0]["job_id"])
    assert p0["verdict"] == "hit" and p0["ratio"] == "5.0"
    assert len([i for i in sh.rows("Ideas") if i["priority"] == "high"]) == 1     # one remake per hit
    assert "BuzzSutra daily report" in env["sent"][-1]
    # next day: strategy uses one remake from the queue
    clock["now"] += dt.timedelta(days=1)
    main.daily()
    newest = sh.rows("Posts")[-3:]
    assert newest[0]["is_remake"] == "yes" and newest[0]["hook"] == "New hook 0"
    # a flop writes a lesson
    sh.add("Posts", {"job_id": "f1", "status": "posted", "posted_at": (clock["now"] - dt.timedelta(days=4)).isoformat(),
                     "yt_id": "ytF", "topic": "t", "hook": "h", "hook_type": "List", "title": "x"})
    env["views"]["ytF"] = 100
    analytics.run(sh)
    assert sh.rows("Lessons")[-1]["lesson"].startswith("Question hooks")


def test_auto_post_mode(env, monkeypatch):
    sh, clock = env["sheet"], env["clock"]
    monkeypatch.setitem(common.CFG["posting"], "require_approval", False)
    fake_ask_json.fc = 1          # fact check passes first time -> no flags
    main.daily()
    posts = sh.rows("Posts")
    assert [p["status"] for p in posts] == ["approved"] * 3
    assert [p["slot"][11:16] for p in posts] == ["12:30", "18:30", "21:00"]
    assert all(auto for _, _, auto in env["previews"]) and "Auto-posting at 12:30" in env["previews"][0][1]
    press(env, "stop", posts[1]["job_id"], 1)                  # cancel the 18:30 one
    clock["now"] = clock["now"].replace(hour=12, minute=35)
    publish.run(sh)
    st = {p["job_id"]: p["status"] for p in sh.rows("Posts")}
    assert st[posts[0]["job_id"]] == "posted" and st[posts[1]["job_id"]] == "cancelled" and st[posts[2]["job_id"]] == "approved"
    clock["now"] = clock["now"].replace(hour=21, minute=5)
    publish.run(sh)
    assert sh.find("Posts", "job_id", posts[2]["job_id"])["status"] == "posted" and len(env["uploads"]) == 2


def test_auto_mode_holds_flagged_and_old_pending(env, monkeypatch):
    sh, clock = env["sheet"], env["clock"]
    sh.add("Posts", {"job_id": "old", "status": "pending", "notes": "", "tg_message_id": "1", "tg_file_id": "f", "description": "{}", "title": "t"})
    sh.add("Posts", {"job_id": "bad", "status": "pending", "notes": "⚠ FACT CHECK not fully passed", "tg_message_id": "2", "tg_file_id": "f", "description": "{}", "title": "t"})
    monkeypatch.setitem(common.CFG["posting"], "require_approval", False)
    publish.run(sh)
    assert sh.find("Posts", "job_id", "old")["status"] == "approved"     # made before the switch -> scheduled
    assert sh.find("Posts", "job_id", "bad")["status"] == "pending"      # failed a check -> held for you


def test_next_slot_skips_taken(env):
    env["clock"]["now"] = env["clock"]["now"].replace(hour=13)
    taken = {env["clock"]["now"].replace(hour=18, minute=30, second=0, microsecond=0).isoformat(timespec="minutes")}
    assert publish.next_slot(taken)[11:16] == "21:00"


def test_script_validate():
    script.validate(SAMPLE)
    bad = copy.deepcopy(SAMPLE); bad["scenes"] = bad["scenes"][1:]
    with pytest.raises(AssertionError):
        script.validate(bad)
    slow = copy.deepcopy(SAMPLE); slow["scenes"][1]["cap"] = " ".join(["word"] * 25)
    with pytest.raises(AssertionError, match="split it"):
        script.validate(slow)


def test_trending_keeps_big_ai_shorts_only(env):
    sh = env["sheet"]
    n = research.trending(sh)
    saved = [o for o in sh.rows("Outliers") if o["source"].startswith("trend")]
    assert n == len(saved) == 6                      # 3 English + 3 Hinglish searches, 1 good Short each
    assert all(o["video_id"].endswith("0") for o in saved)          # small and non-AI ones dropped
    assert sh.get_state("trend_idx_en") == "3"
    assert research.trending(sh) == 3 + 3                                 # next searches in the rotation
    tn = research.trending_now(sh)
    assert tn and tn[0]["views"] == 400000 and tn[0]["search"]


def test_strategy_sees_trending(env, monkeypatch):
    sh = env["sheet"]; research.trending(sh)
    seen = []
    def spy(prompt, **k):
        seen.append(prompt); return fake_ask_json(prompt, **k)
    monkeypatch.setattr(gemini, "ask_json", spy)
    strategy.plan(sh)
    assert "TRENDING THIS WEEK" in seen[0] and "Fix bad audio with AI" in seen[0]


def test_prune_keeps_best_per_language(env):
    sh = env["sheet"]
    for i in range(14):
        sh.add("Channels", {"channel_id": f"E{i}", "lang": "en", "source": "search", "median_views": str(1000 * i)})
    sh.add("Channels", {"channel_id": "H0", "lang": "hi", "source": "seed", "median_views": "5"})
    research.prune(sh)
    active = [c["channel_id"] for c in sh.rows("Channels") if c["source"] not in research.INACTIVE]
    assert len([a for a in active if a.startswith("E")]) == 10 and "E0" not in active and "E13" in active and "H0" in active


def test_discovery_runs_both_languages_when_list_is_full(env, monkeypatch):
    sh = env["sheet"]
    for i in range(25):
        sh.add("Channels", {"channel_id": f"E{i}", "lang": "en", "source": "search", "median_views": "100"})
    langs = []
    monkeypatch.setattr(youtube, "search_short_channels", lambda q, a, lang="en": langs.append(lang) or {f"N{lang}{q[:4]}": "x"})
    research.discover_channels(sh)
    assert "hi" in langs and "en" in langs


def test_off_topic_rechecked_once_with_wider_words(env, monkeypatch):
    sh = env["sheet"]
    sh.add("Channels", {"channel_id": "UCweb", "lang": "en", "source": "off-topic"})
    def vinfo(ids):
        return [{"video_id": v, "channel_id": "c", "channel": "", "text": "", "title": ("This website will save hours" if j % 3 == 0 else "Funny cat"),
                 "published": "2026-11-25T00:00:00Z", "seconds": 40, "views": 1000, "likes": 0, "comments": 0} for j, v in enumerate(ids)]
    monkeypatch.setattr(youtube, "videos_info", vinfo)
    research.scan(sh)
    assert sh.find("Channels", "channel_id", "UCweb")["source"] == "search"
    assert sh.get_state("relevance_version") == "2"


def test_gemini_video_skips_model_that_refuses(gem, monkeypatch):
    use, calls, slept = gem
    monkeypatch.setitem(gemini.G, "video", ["gemini-3.5-flash-lite", "gemini-2.5-flash"])
    use(lambda m: _R(403, '{"error":"PERMISSION_DENIED"}') if m == "gemini-3.5-flash-lite" else _R(200, '{"candidates":[{"content":{"parts":[{"text":"{\\"hook_line\\":\\"hi\\"}"}]}}]}'))
    assert gemini.video_json("https://www.youtube.com/watch?v=x", "p")["hook_line"] == "hi"
    assert calls == ["gemini-3.5-flash-lite", "gemini-2.5-flash"]
    use(lambda m: _R(200, OK_BODY))
    gemini.text("hi")                                        # the refusal does not block normal text calls
    assert calls[-1] == "gemini-3.5-flash-lite"


def test_titles_cleaned_and_best_picked(env):
    sc = copy.deepcopy(SAMPLE); sc.pop("title")
    sc["titles"] = ["Zero Interview Calls? Fix It #shorts", "Recruiters skip this line #Shorts #shorts", ""]
    assert script.title_options(sc) == ["Zero Interview Calls? Fix It #shorts", "Recruiters skip this line #shorts"]
    assert script.pick_title(sc, "resume") == "Recruiters skip this line #shorts"
    bad = copy.deepcopy(SAMPLE); bad.pop("cover_text")
    with pytest.raises(AssertionError):
        script.validate(bad)


def test_cover_goes_to_telegram_and_becomes_thumbnail(env, monkeypatch):
    sh, clock = env["sheet"], env["clock"]
    monkeypatch.setitem(common.CFG["posting"], "require_approval", False)
    fake_ask_json.fc = 1
    main.daily()
    p = sh.rows("Posts")[0]
    assert json.loads(p["description"])["cover"].startswith("photo_")
    assert p["title"] == script.title_options(SAMPLE)[1]                     # option the judge picked
    clock["now"] = clock["now"].replace(hour=12, minute=35)
    publish.run(sh)
    assert env["thumbs"] == ["yt1"] and any("Thumbnail set" in m for m in env["sent"])
    def refuse(vid, path): raise RuntimeError("403 forbidden: channel not verified")
    monkeypatch.setattr(youtube, "set_thumbnail", refuse)
    assert "youtube.com/verify" in publish.set_cover("yt9", "photo_x", "J9")


def test_last_round_removes_disputed_claims(env, monkeypatch):
    seen = []
    def fc_fail_until_strip(prompt, search=False, **k):
        if "FINAL FIX" in prompt:
            seen.append("strip"); d = copy.deepcopy(SAMPLE); d["scenes"][1]["cap"] = "Has a free plan"; return d
        if "result-first 15-20 second Shorts" in prompt:
            return copy.deepcopy(SAMPLE)
        if "strict fact-checker" in prompt:
            return {"pass": "Has a free plan" in prompt, "issues": [{"claim": "X is completely free", "problem": "freemium", "fix": "free plan"}]}
        return fake_ask_json(prompt, search, **k)
    monkeypatch.setattr(gemini, "ask_json", fc_fail_until_strip)
    sc, issues = script.produce({"topic": "t"})
    assert seen == ["strip"] and issues is None and sc["scenes"][1]["cap"] == "Has a free plan"


def test_ai_frame_note_does_not_hold(env, monkeypatch):
    sh = env["sheet"]
    monkeypatch.setitem(common.CFG["posting"], "require_approval", False)
    monkeypatch.setattr(produce.frame_check, "check", lambda res: ["AI: scene 3: text looks cramped"])
    fake_ask_json.fc = 1
    produce.make(sh, {"topic": "t", "hook": "h", "hook_type": "Question"}, "J1")
    p = sh.find("Posts", "job_id", "J1")
    assert p["status"] == "approved" and "AI frame note" in p["notes"] and "⚠" not in p["notes"]
    monkeypatch.setattr(produce.frame_check, "check", lambda res: ["scene 2 (step): text too long"])
    fake_ask_json.fc = 1
    produce.make(sh, {"topic": "t", "hook": "h", "hook_type": "Question"}, "J2")
    assert sh.find("Posts", "job_id", "J2")["status"] == "pending"            # a measured layout error still holds


def test_failed_video_retried_end_of_run_then_in_posting_runs(env, monkeypatch):
    sh = env["sheet"]
    calls = {"n": 0}
    real = produce.make
    def flaky(sheet, job, job_id):
        calls["n"] += 1
        if job_id.endswith("-2") and calls["n"] < 6:
            raise RuntimeError("Gemini failed after 6 attempts: 503")
        return real(sheet, job, job_id)
    monkeypatch.setattr(main, "make", flaky); monkeypatch.setattr(publish, "make", flaky)
    main.daily()
    q = json.loads(sh.get_state("retry_jobs"))
    assert [r["job_id"] for r in q] == ["BZ261201-2"] and any("failed twice" in m for m in env["sent"])
    publish.run(sh)                                                     # 5th call: still failing
    assert json.loads(sh.get_state("retry_jobs"))[0]["tries"] == 3
    publish.run(sh)                                                     # 6th call succeeds
    assert sh.find("Posts", "job_id", "BZ261201-2") is not None
    assert json.loads(sh.get_state("retry_jobs")) == []


def test_held_videos_expire_after_two_days(env):
    sh, clock = env["sheet"], env["clock"]
    sh.add("Posts", {"job_id": "old", "status": "pending", "notes": "⚠ FACT CHECK", "tg_message_id": "1",
                     "created": (clock["now"] - dt.timedelta(days=3)).isoformat(timespec="minutes")})
    sh.add("Posts", {"job_id": "new", "status": "pending", "notes": "⚠ FACT CHECK", "tg_message_id": "2",
                     "created": (clock["now"] - dt.timedelta(hours=5)).isoformat(timespec="minutes")})
    publish.run(sh)
    assert sh.find("Posts", "job_id", "old")["status"] == "expired" and sh.find("Posts", "job_id", "new")["status"] == "pending"


def test_instagram_failure_does_not_block_youtube(env, monkeypatch):
    sh, clock = env["sheet"], env["clock"]
    monkeypatch.setitem(common.CFG["posting"], "require_approval", False)
    monkeypatch.setitem(common.CFG["posting"], "instagram", True)
    def boom(*a, **k): raise RuntimeError("400 token expired")
    monkeypatch.setattr(publish.instagram, "publish_reel", boom)
    fake_ask_json.fc = 1
    main.daily()
    clock["now"] = clock["now"].replace(hour=12, minute=35)
    publish.run(sh)
    p = sh.rows("Posts")[0]
    assert p["status"] == "posted" and p["yt_id"] == "yt1" and any("Instagram not posted" in m for m in env["sent"])


def test_instagram_picks_host_by_token_type(env, monkeypatch):
    from agent import instagram
    sh = env["sheet"]
    calls = []
    class R:
        def __init__(s, d): s.d = d
        def json(s): return s.d
    def fake_http(method, url, **k):
        calls.append(url)
        if url.endswith("/media"): return R({"id": "c1"})
        if "refresh_access_token" in url: return R({"access_token": "IGnew"})
        if url.endswith("/c1"): return R({"status_code": "FINISHED"})
        return R({"id": "m1"})
    monkeypatch.setattr(instagram, "http", fake_http)
    monkeypatch.setattr(instagram, "env", lambda k: {"IG_ACCESS_TOKEN": "EAAsystemuser", "IG_USER_ID": "178"}[k])
    p = os.path.join(common.WORK, "t.mp4"); open(p, "wb").write(b"x")
    assert instagram.publish_reel(sh, p, "cap") == "m1"
    assert calls[0].startswith("https://graph.facebook.com/") and not any("refresh" in c for c in calls)
    calls.clear()
    monkeypatch.setattr(instagram, "env", lambda k: {"IG_ACCESS_TOKEN": "IGold", "IG_USER_ID": "178"}[k])
    instagram.publish_reel(sh, p, "cap")
    assert "refresh_access_token" in calls[0] and calls[1].startswith("https://graph.instagram.com/")


def test_posts_up_to_30_min_early_not_more(env, monkeypatch):
    sh, clock = env["sheet"], env["clock"]
    monkeypatch.setitem(common.CFG["posting"], "require_approval", False)
    fake_ask_json.fc = 1
    main.daily()
    clock["now"] = clock["now"].replace(hour=11, minute=50)      # 40 min before the 12:30 slot
    publish.run(sh)
    assert not env["uploads"]
    clock["now"] = clock["now"].replace(hour=12, minute=5)       # 25 min before
    publish.run(sh)
    assert len(env["uploads"]) == 1


def test_youtube_text_cleaned():
    assert youtube.clean_text("Use <your topic> here", 100) == "Use ‹your topic› here"
    assert len(youtube.clean_text("🙂" * 2000, 4900).encode()) <= 4900
    assert youtube.clean_tags(["ai <tools>", "x" * 70] + ["tag"] * 30) [0] == "ai ‹tools›"


def test_failing_post_gives_up_after_three(env, monkeypatch):
    sh, clock = env["sheet"], env["clock"]
    monkeypatch.setitem(common.CFG["posting"], "require_approval", False)
    fake_ask_json.fc = 1
    main.daily()
    def bad(*a, **k): raise RuntimeError("400 invalidDescription")
    monkeypatch.setattr(youtube, "upload_short", bad)
    clock["now"] = clock["now"].replace(hour=12, minute=35)
    n0 = len(env["sent"])
    for _ in range(4):
        publish.run(sh)
    p = sh.find("Posts", "job_id", sh.rows("Posts")[0]["job_id"])
    msgs = [m for m in env["sent"][n0:] if "BZ" in m and ("failed" in m or "Gave up" in m)]
    assert p["status"] == "failed" and len(msgs) == 2          # one "failed" + one "gave up", no spam


def test_instagram_retried_in_later_run(env, monkeypatch):
    sh, clock = env["sheet"], env["clock"]
    monkeypatch.setitem(common.CFG["posting"], "require_approval", False)
    monkeypatch.setitem(common.CFG["posting"], "instagram", True)
    state = {"n": 0}
    def flaky(*a, **k):
        state["n"] += 1
        if state["n"] == 1: raise RuntimeError("400 ProcessingFailedError")
        return "ig1"
    monkeypatch.setattr(publish.instagram, "publish_reel", flaky)
    monkeypatch.setattr(publish.instagram, "comment", lambda *a, **k: "c1")
    fake_ask_json.fc = 1
    main.daily()
    clock["now"] = clock["now"].replace(hour=12, minute=35)
    publish.run(sh)                       # YouTube posts, Instagram fails, retry_instagram tries again
    p = sh.rows("Posts")[0]
    assert p["status"] == "posted" and p["ig_id"] == "ig1"


# ---------- repeat fixes (Dec 17)
from agent import topics


def test_same_problem_different_wording_is_a_repeat():
    assert topics.similar("Make Any Photo Dance in 30 Seconds (Free)", "Secret AI Turns Photos Into Dancing Clips")
    assert topics.similar("Make Any Photo Dance in 60 Seconds", "Hidden AI Trick to Animate Any Image")
    assert topics.similar("Noisy phone mic? Fix it in 10 seconds", "Turn Phone Audio into Studio Sound in Seconds")
    assert topics.similar("Make your pet photo talk in seconds", "Make Any Pet Talk in 10 Seconds (Free)")
    assert topics.similar("Turn 20 Pages into a Quiz in 10 Seconds", "Turn 50-page PDFs into Practice Tests in 10s")
    assert not topics.similar("Fix Blurry Photos in 10 Seconds", "Photo to Excel table in 5 seconds")
    assert not topics.similar("Create Viral Talking Videos with Hedra", "Create Viral Stickman Videos for FREE")
    assert not topics.similar("Make your pet photo talk", "Translate your video in your real voice")


def test_strategy_rejects_repeats_and_asks_again(env, monkeypatch):
    sh = env["sheet"]
    sh.add("ContentMap", {"topic": "Make Any Photo Dance in 30 Seconds", "date": "2026-11-25"})
    sh.add("ContentMap", {"topic": "Fix muffled phone audio", "date": "2026-11-28"})
    calls = []
    def ask(prompt, **k):
        if "content strategist" in prompt:
            calls.append(prompt)
            if len(calls) == 1:
                return [{"topic": "Make Any Photo Dance in 60 Seconds", "hook_type": "Question"},
                        {"topic": "Noisy phone mic fix", "hook_type": "Question"},
                        {"topic": "Summarize long PDFs", "hook_type": "Question"}]
            return [{"topic": "Remove photo background", "hook_type": "Question"},
                    {"topic": "Write cover letters fast", "hook_type": "Question"}]
        return fake_ask_json(prompt, **k)
    monkeypatch.setattr(gemini, "ask_json", ask)
    monkeypatch.setattr(strategy.research, "trending_now", lambda s, n: [])
    jobs = strategy.plan(sh)
    assert [j["topic"] for j in jobs] == ["Summarize long PDFs", "Remove photo background", "Write cover letters fast"]
    assert "Pick 2 topics" in calls[1] and "REJECTED as repeats" in calls[1] and "Make Any Photo Dance in 60" in calls[1]
    assert "took off" not in calls[0]


def test_only_one_remake_per_week_and_never_a_remake_of_a_remake(env, monkeypatch):
    sh = env["sheet"]
    monkeypatch.setattr(strategy.research, "trending_now", lambda s, n: [])
    sh.add("Posts", {"job_id": "R1", "is_remake": "yes", "created": "2026-11-27T12:00"})      # remake 4 days ago
    sh.add("Ideas", {"idea_id": "A-r1", "topic": "Pet talk", "hook": "h", "source_job": "A", "priority": "high", "added": "2026-11-30"})
    assert not any(j.get("is_remake") for j in strategy.plan(sh))                            # inside the 7-day gap
    env["clock"]["now"] += dt.timedelta(days=4)
    sh.add("Ideas", {"idea_id": "R1-r1", "topic": "x", "hook": "h", "source_job": "R1", "priority": "high", "added": "2026-12-04"})
    jobs = strategy.plan(sh)
    assert [j["idea_id"] for j in jobs if j.get("is_remake")] == ["A-r1"]
    assert sh.find("Ideas", "idea_id", "R1-r1")["used"] == "skipped"                         # remake of a remake dropped


def test_hit_that_is_a_remake_is_not_remade(env):
    sh, clock = env["sheet"], env["clock"]
    for i in range(5):
        sh.add("Posts", {"job_id": f"old{i}", "status": "posted", "checked_at": "x", "yt_views": "100"})
    sh.add("Posts", {"job_id": "R9", "status": "posted", "is_remake": "yes", "yt_id": "ytR",
                     "posted_at": (clock["now"] - dt.timedelta(days=4)).isoformat(), "topic": "t", "hook": "h", "title": "x"})
    env["views"]["ytR"] = 900
    analytics.run(sh)
    assert sh.find("Posts", "job_id", "R9")["verdict"] == "hit" and sh.rows("Ideas") == []


def test_instagram_retry_finds_reel_already_live_and_does_not_repost(env, monkeypatch):
    sh, clock = env["sheet"], env["clock"]
    monkeypatch.setitem(common.CFG["posting"], "require_approval", False)
    monkeypatch.setitem(common.CFG["posting"], "instagram", True)
    monkeypatch.setattr(publish.instagram, "comment", lambda *a, **k: "c1")
    def fails_but_published(*a, **k): raise RuntimeError("Instagram processing timed out")
    monkeypatch.setattr(publish.instagram, "_publish_reel", fails_but_published)
    live = {"data": []}
    monkeypatch.setattr(publish.instagram, "find_posted", lambda s, cap, since: live["data"][0] if live["data"] else None)
    monkeypatch.setattr(publish.instagram.time, "sleep", lambda s: None)
    fake_ask_json.fc = 1
    main.daily()
    clock["now"] = clock["now"].replace(hour=12, minute=35)
    live["data"] = []
    publish.post_due(sh)                                   # Meta says it failed, nothing on the account yet
    p = sh.rows("Posts")[0]
    assert p["status"] == "posted" and p["ig_id"] == ""
    live["data"] = ["igLIVE"]                              # ...but it actually went live a bit later
    uploads = []
    monkeypatch.setattr(publish.instagram, "_publish_reel", lambda *a: uploads.append(1) or "igNEW")
    publish.retry_instagram(sh)
    assert sh.rows("Posts")[0]["ig_id"] == "igLIVE" and uploads == []


def test_instagram_error_after_publish_is_caught_on_the_spot(env, monkeypatch):
    monkeypatch.setattr(publish.instagram, "_publish_reel", lambda *a: (_ for _ in ()).throw(RuntimeError("500 media_publish")))
    monkeypatch.setattr(publish.instagram, "find_posted", lambda s, cap, since: "igOK")
    assert publish.instagram.publish_reel(env["sheet"], "x.mp4", "cap") == "igOK"


def test_instagram_retry_skipped_when_account_cannot_be_checked(env, monkeypatch):
    def down(*a): raise RuntimeError("API down")
    monkeypatch.setattr(publish.instagram, "find_posted", down)
    monkeypatch.setattr(publish.instagram, "_publish_reel", lambda *a: "igDUP")
    with pytest.raises(RuntimeError):
        publish.instagram.publish_reel(env["sheet"], "x.mp4", "cap", since=env["clock"]["now"])


def test_youtube_id_saved_even_if_later_step_crashes(env, monkeypatch):
    sh, clock = env["sheet"], env["clock"]
    monkeypatch.setitem(common.CFG["posting"], "require_approval", False)
    monkeypatch.setitem(common.CFG["posting"], "instagram", False)
    monkeypatch.setattr(publish, "set_cover", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    fake_ask_json.fc = 1
    main.daily()
    clock["now"] = clock["now"].replace(hour=12, minute=35)
    publish.post_due(sh)
    publish.post_due(sh)
    assert sh.rows("Posts")[0]["yt_id"] == "yt1" and env["uploads"].count(env["uploads"][0]) == 1


# ---------- result-first videos + Instagram DMs (Dec 24)
from agent import images, ig_dm
REAL_DM_RUN, REAL_PREPARE = ig_dm.run, images.prepare


def test_script_rules_for_result_first_format():
    for change, msg in [(lambda d: d.pop("visuals"), "visuals"), (lambda d: d["visuals"].update(before_prompt=""), "before_prompt"),
                        (lambda d: d["scenes"].pop(3), "reveal"), (lambda d: d.update(full_prompt="x" * 1000), "too long"),
                        (lambda d: d["scenes"][1].update(cap=" ".join(["w"] * 14)), "split it")]:
        bad = copy.deepcopy(SAMPLE); change(bad)
        with pytest.raises(AssertionError, match=msg):
            script.validate(bad)


def test_text_result_shows_the_real_ai_answer(env, monkeypatch):
    sc = copy.deepcopy(SAMPLE); sc["visuals"]["kind"] = "text"
    sc["scenes"][3] = {"type": "before_after", "before": "Handled sales", "after": "INVENTED", "vo": "Look at that", "cap": "Look at that"}
    monkeypatch.setattr(script, "write", lambda *a, **k: copy.deepcopy(sc))
    monkeypatch.setattr(script, "fact_check", lambda s: {"pass": True})
    out, _ = script.produce({"topic": "t"})
    assert out["scenes"][3]["after"] == "Grew sales 32% in 12 months."


def test_instagram_version_and_caption():
    ig = script.instagram_version(SAMPLE)
    assert "DM" in ig["scenes"][-1]["cap"] and "comments" in SAMPLE["scenes"][-1]["cap"]
    c = script.instagram_caption("Line one\nFull prompt in the comments 👇\n#ai #x")
    assert "in the comments" not in c and c.splitlines()[-1] == "#ai #x" and 'Comment "AI Prompt"' in c
    assert script.instagram_caption(c) == c


def test_no_picture_no_video(env, monkeypatch):
    def none(*a): raise RuntimeError("no image")
    monkeypatch.setattr(produce.images, "prepare", none)
    with pytest.raises(RuntimeError):
        produce.make(env["sheet"], {"topic": "t", "hook": "h", "hook_type": "Question"}, "J1")
    assert env["sheet"].rows("Posts") == []


def test_pollinations_waits_then_gets_image(monkeypatch, tmp_path):
    n, slept = {"n": 0}, []
    class R:
        def __init__(s, c, t, b): s.status_code, s.headers, s.content = c, {"content-type": t}, b
    def get(url, timeout=0):
        n["n"] += 1
        return R(402, "text/html", b"") if n["n"] < 3 else R(200, "image/jpeg", b"\xff\xd8" + b"x" * 6000)
    monkeypatch.setattr(images.requests, "get", get); monkeypatch.setattr(images.time, "sleep", slept.append)
    monkeypatch.delenv("CF_ACCOUNT_ID", raising=False)
    images.generate("a cat", str(tmp_path / "a.jpg"), 1)
    assert slept == [50, 50] and (tmp_path / "a.jpg").exists()


def test_cloudflare_first_when_secrets_exist(monkeypatch, tmp_path):
    import base64
    monkeypatch.setenv("CF_ACCOUNT_ID", "a"); monkeypatch.setenv("CF_API_TOKEN", "b")
    class R:
        status_code = 200
        def json(s): return {"result": {"image": base64.b64encode(b"\xff\xd8" + b"x" * 6000).decode()}}
    sent = []
    monkeypatch.setattr(images.requests, "post", lambda *a, **k: sent.append(k["json"]) or R())
    monkeypatch.setattr(images, "_pollinations", lambda *a: 1 / 0)
    images.generate("a cat", str(tmp_path / "a.jpg"), 1)
    assert set(sent[0]) == {"prompt", "steps"}          # Cloudflare answers 400 to any other field (e.g. seed)


def test_bad_picture_is_redone_once_then_fails(monkeypatch, tmp_path):
    seeds = []
    monkeypatch.setattr(images, "generate", lambda p, path, seed: seeds.append(seed))
    monkeypatch.setattr(images, "looks_ok", lambda *a: False)
    with pytest.raises(RuntimeError, match="no usable"):
        REAL_PREPARE(copy.deepcopy(SAMPLE), str(tmp_path), "J")
    assert len(seeds) == 2


def test_posting_uses_ig_video_and_no_public_prompt_there(env, monkeypatch):
    sh, clock = env["sheet"], env["clock"]
    monkeypatch.setitem(common.CFG["posting"], "require_approval", False)
    got, ig_comments = [], []
    monkeypatch.setattr(telegram, "download", lambda fid, dest: got.append(fid) or dest)
    monkeypatch.setattr(publish.instagram, "publish_reel", lambda *a, **k: "ig1")
    monkeypatch.setattr(publish.instagram, "comment", lambda *a: ig_comments.append(a))
    fake_ask_json.fc = 1
    main.daily()
    clock["now"] = clock["now"].replace(hour=12, minute=35)
    publish.run(sh)
    assert any(g.startswith("vid_") and g.endswith("_ig.mp4") for g in got)
    assert ig_comments == [] and len(env["comments"]) == 1            # YouTube still gets the prompt comment


@pytest.fixture
def dm(env, monkeypatch):
    sh, clock = env["sheet"], env["clock"]
    sh.add("Posts", {"job_id": "J1", "status": "posted", "ig_id": "M1", "posted_at": (clock["now"] - dt.timedelta(days=1)).isoformat(),
                     "description": json.dumps({"prompt": "THE PROMPT"})})
    monkeypatch.setattr(ig_dm, "now", lambda: clock["now"])
    monkeypatch.setattr(ig_dm.instagram, "_token", lambda s: "IGx")
    monkeypatch.setattr(ig_dm, "env", lambda k: "178")
    st = {"calls": [], "fail": None}
    ts = "2026-11-30T20:00:00+0000"
    data = [{"id": "c1", "text": "AI Prompt", "username": "ravi", "timestamp": ts}, {"id": "c2", "text": "ai prompt pls", "username": "asha", "timestamp": ts},
            {"id": "c3", "text": "nice video", "username": "x", "timestamp": ts}, {"id": "c4", "text": "prompt", "username": "buzzsutra.ai", "timestamp": ts},
            {"id": "c5", "text": "AI prompt", "username": "old", "timestamp": "2026-11-20T10:00:00+0000"}]
    class R:
        def json(s): return {"data": data}
    def http(method, url, **k):
        if method == "GET": return R()
        st["calls"].append((url.split("/")[-2] + "/" + url.split("/")[-1], k))
        if url.endswith("/messages") and st["fail"]:
            r = type("X", (), {"status_code": st["fail"]})()
            raise common.requests.HTTPError("refused", response=r)
        return R()
    monkeypatch.setattr(ig_dm, "http", http)
    return sh, st, env


def test_dm_sent_once_per_comment(dm):
    sh, st, env = dm
    assert REAL_DM_RUN(sh) == 2
    msgs = [k["json"] for u, k in st["calls"] if u == "178/messages"]
    assert [m["recipient"]["comment_id"] for m in msgs] == ["c1", "c2"] and "THE PROMPT" in msgs[0]["message"]["text"]
    st["calls"].clear()
    assert REAL_DM_RUN(sh) == 0 and st["calls"] == []


def test_dm_refused_gives_prompt_as_reply(dm):
    sh, st, env = dm
    st["fail"] = 403
    REAL_DM_RUN(sh)
    replies = [k["data"]["message"] for u, k in st["calls"] if u.endswith("/replies")]
    assert len(replies) == 2 and all("THE PROMPT" in r for r in replies) and any("refused 2 DM" in m for m in env["sent"])


def test_dm_temporary_error_is_retried_not_dropped(dm):
    sh, st, env = dm
    st["fail"] = 503
    REAL_DM_RUN(sh)
    assert not [u for u, k in st["calls"] if u.endswith("/replies")]
    st["fail"] = None
    assert REAL_DM_RUN(sh) == 2
