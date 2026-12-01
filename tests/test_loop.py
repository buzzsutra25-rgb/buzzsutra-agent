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
        return [{"topic": f"Topic {i}", "category": "jobs", "hook": f"Hook {i}", "hook_type": "Question",
                 "angle": "x", "reference_video_id": ""} for i in range(3)]
    if "COMPLETE 45-75 second Shorts" in prompt:
        return copy.deepcopy(SAMPLE)
    if "fact-checker" in prompt:
        fake_ask_json.fc += 1
        return {"pass": fake_ask_json.fc % 2 == 0, "issues": [{"claim": "c", "problem": "p", "fix": "f"}], "sources": ["https://x.com"]}
    if "3 NEW hooks" in prompt:
        return [{"hook": f"New hook {i}", "hook_type": "Story"} for i in range(3)]
    if "specific competitor report" in prompt:
        return {"per_channel": [{"channel": "TUC0", "summary": "Does X."}], "what_works": ["Question hooks 3x"],
                "hook_formulas": ["Kya aap [x] jaante ho?"], "avoid": ["long intros"], "ideas": ["Resume — hook"]}
    if "These are viral YouTube Shorts" in prompt:
        items = json.loads(prompt[prompt.index("Videos: ") + 8:])
        return [{"video_id": i["video_id"], "hook_line": i["title"], "onscreen_text": i["title"], "hook_type": "List",
                 "topic": "t", "why_it_works": "w"} for i in items]
    if "FLOPPED" in prompt:
        return {"lesson": "Question hooks beat list hooks for you.", "evidence": "0.3x"}
    raise AssertionError(prompt[:80])


fake_ask_json.fc = 0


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
    comments = []
    monkeypatch.setattr(youtube, "post_comment", lambda vid, text: comments.append((vid, text)) or "c1")
    monkeypatch.setattr(youtube, "channels_info", lambda ids: {i: {"title": "T" + i, "subscribers": 50000, "uploads": "UU" + i} for i in ids})
    monkeypatch.setattr(youtube, "recent_videos", lambda pl, limit=50: [f"{pl}v{j}" for j in range(30)])

    def vinfo(ids):
        return [{"video_id": v, "channel_id": "c", "title": ("DD News bulletin " if v.startswith("UUUCoff") else "Free AI tool ") + v, "published": "2026-11-25T00:00:00Z", "seconds": 40,
                 "views": 500000 if v.endswith("v3") else 10000 + j, "likes": 0, "comments": 0} for j, v in enumerate(ids)]
    monkeypatch.setattr(youtube, "videos_info", vinfo)
    uploads = []
    monkeypatch.setattr(youtube, "upload_short", lambda p, t, d, tags: (uploads.append(t) or f"yt{len(uploads)}", "public"))
    views = {}
    monkeypatch.setattr(youtube, "video_stats", lambda vid, a, b: {"yt_views": views.get(vid, 1000), "yt_avg_view_pct": 70,
                                                                   "yt_likes": 1, "yt_shares": 0, "yt_subs": 0})
    # render + telegram
    def fake_render(sc, out, stills_dir=None):
        open(out, "wb").write(b"mp4"); return {"total": 38, "voice": "edge", "layout_problems": [], "stills": []}
    monkeypatch.setattr(produce, "render", fake_render)
    sent, cbs = [], []
    monkeypatch.setattr(telegram, "send", lambda t: sent.append(t))
    previews = []
    monkeypatch.setattr(telegram, "send_preview", lambda j, p, c, auto=False: (previews.append((j, c, auto)) or len(previews) + 100, "file_" + j))
    monkeypatch.setattr(telegram, "updates", lambda off: [u for u in cbs if u["update_id"] >= off])
    monkeypatch.setattr(telegram, "answer", lambda *a: None)
    monkeypatch.setattr(telegram, "mark", lambda *a: None)
    monkeypatch.setattr(telegram, "chat_id", lambda: "42")
    monkeypatch.setattr(telegram, "download", lambda fid, dest: (open(dest, "wb").write(b"x"), dest)[1])
    sh = FakeSheet()
    monkeypatch.setattr(main, "Sheet", lambda: sh)
    monkeypatch.setitem(common.CFG["posting"], "require_approval", True)   # each test sets the mode it checks
    return dict(sheet=sh, clock=clock, sent=sent, cbs=cbs, uploads=uploads, views=views, comments=comments, previews=previews)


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
    assert analytics.verdict(40, [100] * 5) == (0.4, "flop")
    assert analytics.verdict(100, [100] * 5) == (1.0, "normal")


def test_full_loop(env):
    sh, clock = env["sheet"], env["clock"]
    main.daily()
    langs = [c["lang"] for c in sh.rows("Channels")]
    assert langs.count("hi") == 6 and langs.count("en") == 4                   # 3 Hinglish seeds + 3 found; 4 English found
    assert len(sh.t["Outliers"]) == 10 and len(sh.t["HookBank"]) == 10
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
    assert env["comments"] and env["comments"][0][0] == "yt1" and "[paste your line]" in env["comments"][0][1] and "Full prompt" in env["comments"][0][1]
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
    assert len([i for i in sh.rows("Ideas") if i["priority"] == "high"]) == 3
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
