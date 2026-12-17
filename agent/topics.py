"""Topic repeat check (pure functions, unit-tested).
Two topics count as the same when they share the same core problem words, even if the tool,
wording or number differs: "Make Any Photo Dance in 30 Seconds" == "Secret AI Turns Photos Into Dancing Clips"."""
import datetime as dt, re

STOP = set("""a an the any your my you yours in on of for to with into from and or this that it its how make makes
making made turn turns turning get gets got free ai tool tools app apps using use used second seconds sec secs
minute minutes min mins hour hours daily shorts short trick tricks hack hacks secret hidden viral fast faster quick
quickly easy easily instant instantly now new best real try never stop just one like pro can t cant don dont fix fixes
fixed without no every all is are be will what why who more less than at by as so up out do does even only same
your own ever top simple simply smart way ways tip tips getting create creates generate generates build builds
find finds auto video videos clip clips reel reels""".split())

SYN = {"image": "photo", "picture": "photo", "pic": "photo", "selfie": "photo", "photograph": "photo",
       "dance": "animate", "dancing": "animate", "animation": "animate", "animated": "animate", "animating": "animate",
       "mic": "audio", "microphone": "audio", "sound": "audio", "voice": "audio",
       "quiz": "test", "quizzes": "test", "exam": "test", "exams": "test",
       "pdf": "page", "pdfs": "page", "document": "page", "documents": "page",
       "cv": "resume", "talking": "talk", "speak": "talk", "speaking": "talk"}


def _stem(w):
    for suf in ("ing", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def keywords(topic):
    out = set()
    for w in re.findall(r"[a-z0-9]+", str(topic).lower()):
        if re.fullmatch(r"\d+[smhx]?", w):        # 10, 30s, 5x
            continue
        w = SYN.get(w, w)
        if w in STOP:
            continue
        w = SYN.get(_stem(w), _stem(w))
        if w not in STOP and len(w) > 1:
            out.add(w)
    return out


def similar(a, b):
    A, B = keywords(a), keywords(b)
    if not A or not B:
        return False
    shared = len(A & B)
    return A == B or (shared >= 2 and shared / min(len(A), len(B)) >= 0.6)


def find_repeat(topic, recent):
    """First recent topic that `topic` repeats, or None."""
    return next((r for r in recent if similar(topic, r)), None)


def recent_topics(cmap_rows, today_str, days):
    """Topics from the ContentMap made/planned in the last `days` days (rows without a date count as recent)."""
    t = dt.date.fromisoformat(today_str)
    out = []
    for r in cmap_rows:
        try:
            d = dt.date.fromisoformat(str(r.get("date", ""))[:10])
        except ValueError:
            d = None
        if d is None or (t - d).days <= days:
            out.append(r["topic"])
    return out
