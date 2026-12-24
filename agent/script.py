"""Script agent + Fact-check agent. Output is a scene list the video engine renders directly."""
import copy, re
from .common import CFG, LANG, log, jdump
from . import gemini
from .images import EFFECTS

C = CFG["channel"]

SCHEMA = """Write everything in {lang}.
Return JSON:
{
 "titles": ["5 different YouTube titles, see TITLE RULES"],
 "cover_text": "THUMBNAIL text: 2-4 words, max 22 chars, the RESULT in huge letters, wrap the 1-2 strongest words in *stars*",
 "description": "4-6 lines: what the viewer learns, the steps in short, then 'Source:' line naming the official page(s)",
 "tags": ["8-12 tags, the words people type in YouTube search"],
 "ig_caption": "Instagram caption: 2-3 lines + '{ig_hint}' + 6-10 hashtags",
 "full_prompt": "the COMPLETE copy-paste prompt the viewer should use (30-100 words, max 850 characters, with [brackets] for parts they fill in)",
 "visuals": {
   "kind": "photo if the result is a picture, text if the result is writing (resume line, study plan, email...)",
   "result_prompt": "photo: the full_prompt with every [bracket] filled in, written as ONE description of the finished picture (max 90 words). text: a photorealistic scene that shows the topic at a glance (max 50 words)",
   "before_effect": "photo only: blur, dark or bw when the hack repairs a blurry, dark or black-and-white photo, else none",
   "before_prompt": "photo only, when before_effect is none: the plain ordinary photo the viewer starts from, same subject (max 40 words)"
 },
 "sources": ["official URLs backing the claims"],
 "scenes": [ ...6 to 8 scene objects... ]
}
Every scene has "type", "vo" and "cap":
 - {vo_rule}
 - {cap_rule}
Scene types (use the exact fields):
 {"type":"hook","title":"max 22 chars, names the result"}   (the before and after pictures are added for you)
 {"type":"step","pill":"STEP 1","title":"max 40 chars","chips":[{"icon":"emoji","label":"max 14 chars","tag":"max 8 chars"}]}   (1-2 chips)
 {"type":"chat","pill":"STEP 2","prompt":"short version of the prompt as typed, max 160 chars; for text results it asks for ONE short line","note":"max 34 chars tip or empty"}
 {"type":"reveal","pill":"RESULT"}   (kind=photo only: shows the before/after pictures full size)
 {"type":"before_after","pill":"RESULT","before":"max 60 chars, the weak version"}   (kind=text only: the real AI answer is added for you)
 {"type":"statement","title":"max 30 chars, wrap 1-2 key words in *stars*","sub":"max 34 chars","icon":"one emoji"}
 {"type":"cta","title":"max 26 chars with *stars*","button":"FOLLOW","sub":"max 34 chars"}
VISUAL RULES (people swipe away in 1 second unless they SEE the result):
- The change must be obvious on a small phone screen: very different colours, light, setting or style.
  Bad: a photo that is slightly nicer. Good: a dull selfie at home -> a neon movie-poster portrait.
- One clear subject, close up, bright, simple background. Name colours, light and place in the picture prompts.
- No text or logos inside pictures. Never real people's names, brands, films, games or known characters.
TITLE RULES (the title decides if people tap; write 5, each in a different style):
- Lead with the viewer's PROBLEM or the RESULT they get, never with the tool name. Tool name at the end or left out.
  Bad: "Create Viral Talking Videos with Free Hedra AI". Good: "Make Any Photo Talk in 10 Seconds (Free)".
- The hook words must be in the first 40 characters (phones cut the rest). 30-60 characters, then " #shorts".
- Concrete: a number, a time ("in 10 seconds"), "free", or a before→after. Simple words a student uses.
- Styles to cover across the 5: pain question ("Voice notes sound bad?..."), result + time, "Stop doing X",
  hidden/secret feature, comparison or "nobody tells you". Max one emoji, no ALL-CAPS title, no false promises.
- SEARCHABLE: at least 3 of the 5 must contain the exact words a person would type in YouTube search
  ("fix blurry photo free", "remove background from photo"), because half of our views come from search.
CONTENT RULES (short, but the viewer can still DO it):
- Order: hook -> step (which tool, where) -> chat (what to type) -> reveal or before_after (the result) -> one tip or mistake
  (statement) -> cta. 6 to 8 scenes, first = hook, last = cta, exactly one chat scene.
- HARD LIMIT: 36-54 spoken words in the whole video (15-20 seconds). Each "vo" is ONE line of 4-9 words, chat up to 12.
- The hook "vo" names the result the viewer is looking at, in 4-8 words. No intro, no greeting, no channel name.
- The cta "vo" is max 8 words. {cta_example}
- Every factual claim (tool name, free/paid, feature, numbers) must be TRUE today. Never invent statistics.
- "FREE" WORDING (the fact-checker rejects loose claims): call a tool "free" only if the shown steps fully work
  without paying. If it has a free plan with limits, say "free plan", "free to try" or "a few free uses a day";
  never "completely free" or "unlimited". Don't state exact limits, prices or credit counts."""


def schema():
    # SCHEMA has literal JSON braces, so fill placeholders by replace (not str.format)
    s = SCHEMA
    for k in ("lang", "ig_hint", "vo_rule", "cap_rule", "copy", "cta_example"):
        s = s.replace("{" + k + "}", LANG["name"] if k == "lang" else LANG[k])
    return s


def write(job, issues=None, previous=None, strip=False):
    fix = ""
    if strip:
        fix = (f"\nFINAL FIX. The fact-checker still disputes these claims:\n{jdump(issues)}\n"
               f"Previous draft:\n{jdump(previous)}\nKeep the same video, but DELETE every disputed claim, or replace it "
               "with a safe general wording (e.g. 'has a free plan', 'free to try'). Do not add any new specific claims "
               "(no prices, limits, numbers or 'new feature' statements). Keep the same JSON shape.\n")
    elif issues:
        fix = f"\nThe fact-checker rejected the previous draft. Fix ALL of these issues:\n{jdump(issues)}\nPrevious draft:\n{jdump(previous)}\n"
    prompt = f"""You write result-first 15-20 second Shorts for "{C['name']}" ({C['tagline']}).
Audience: {C['audience']}.
Topic: {job['topic']}
Hook to use (adapt lightly): {job.get('hook')}  [type: {job.get('hook_type')}]
Angle: {job.get('angle', '')}
The viewer sees the finished result in the first second, then learns how to get it, then sees it again.
{VERIFY_WRITE()}
{fix}
{schema()}"""
    return gemini.as_dict(gemini.ask_json(prompt, search=True, tier="quality", temperature=0.8))


def VERIFY_WRITE():
    if gemini.search_enabled():
        return "Use Google Search to confirm the tool's current free features before writing."
    return ("Only use tools and features you are certain exist and are free today. Avoid prices, usage limits, "
            "version numbers and brand-new features you cannot be sure about.")


def fact_check(script):
    how = "Use Google Search." if gemini.search_enabled() else "You cannot browse, so judge from what you know and be strict."
    prompt = f"""You are a strict fact-checker for a short educational video about AI tools (India audience).
{how} Check every factual claim in the on-screen text and voice captions below:
tool names, whether it is free, features, steps, numbers. Ignore style.
Claims that are generic advice (e.g. "use real numbers") are fine.
Example outputs shown inside a chat demo are illustrative and fine.

Script: {jdump({'titles': title_options(script), 'cover_text': script.get('cover_text'), 'full_prompt': script.get('full_prompt'), 'scenes': [{k: v for k, v in s.items() if k != 'vo'} for s in script['scenes']]})}

Return ONLY JSON: {{"pass": true/false, "issues": [{{"claim": "...", "problem": "...", "fix": "..."}}], "sources": ["urls"]}}
pass=false for claims that are false or outdated, and for any specific claim (price, limit, "new" feature,
version) you are not highly confident is true today."""
    return gemini.as_dict(gemini.ask_json(prompt, search=True, temperature=0.1))


def demo_answer(prompt):
    """The chat demo shows a REAL answer: we actually run the prompt."""
    ans = gemini.text(prompt + "\n\n(Answer in under 25 words. Plain text, no markdown.)", temperature=0.4)
    ans = " ".join(ans.replace("*", "").split())
    return ans if len(ans) <= 260 else ans[:257].rsplit(" ", 1)[0] + "..."


def _clean_title(t):
    t = " ".join(str(t or "").replace("#shorts", "").replace("#Shorts", "").split()).strip(" -|")
    return (t + " #shorts") if t else ""


def title_options(script):
    opts = [script.get("title")] + list(script.get("titles") or [])
    out = []
    for t in opts:
        c = _clean_title(t)
        if c and c not in out and len(c) <= 100:
            out.append(c)
    return out


def pick_title(script, topic="", trending=None):
    """Title agent: scores the 5 options like a scrolling viewer would, keeps the best."""
    opts = title_options(script)
    if not opts:
        raise AssertionError("no title")
    if len(opts) == 1:
        return opts[0]
    ref = [t["title"] for t in (trending or [])][:12]
    prompt = f"""You judge YouTube Shorts titles for an Indian audience of students and young professionals (18-35).
Topic: {topic}
Titles that are getting the most views in this niche THIS WEEK (for reference): {ref or "n/a"}
Score each option 1-10 for: would a scrolling viewer tap it? Reward a clear problem/result in the first 40 chars,
concrete numbers/time/free, exact words people type in YouTube search, curiosity that the video really pays off, simple words. Punish titles that start
with a tool name few people know, vague words ("amazing", "viral"), clickbait the video can't deliver, or >60 chars.
Options: {jdump(list(enumerate(opts)))}
Return JSON: {{"scores": [{{"i": 0, "score": 7}}], "best": index_of_best}}"""
    try:
        r = gemini.as_dict(gemini.ask_json(prompt, temperature=0.2))
        best = int(r.get("best", 0))
        if 0 <= best < len(opts):
            return opts[best]
    except Exception as e:
        log.warning("title scoring failed (%s), using the first option", str(e)[:120])
    return opts[0]


def validate(script):
    assert title_options(script), "missing titles"
    assert str(script.get("cover_text") or "").strip(), "missing cover_text"
    assert len(str(script["cover_text"]).replace("*", "")) <= 30, "cover_text too long (max 22 chars)"
    prompt = str(script.get("full_prompt") or "").strip()
    assert prompt, "missing full_prompt"
    assert len(prompt) <= 950, "full_prompt too long (max 850 characters)"
    v = script.get("visuals") or {}
    assert v.get("kind") in ("photo", "text"), "visuals.kind must be photo or text"
    assert str(v.get("result_prompt") or "").strip(), "missing visuals.result_prompt"
    if v["kind"] == "photo":
        v["before_effect"] = str(v.get("before_effect") or "none").lower()
        assert v["before_effect"] in EFFECTS, "before_effect must be blur, dark, bw or none"
        assert v["before_effect"] != "none" or str(v.get("before_prompt") or "").strip(), "missing visuals.before_prompt"
    sc = script.get("scenes") or []
    assert 5 <= len(sc) <= 9, f"{len(sc)} scenes (need 6-8)"
    types = [s.get("type") for s in sc]
    assert types[0] == "hook" and types[-1] == "cta", "must start with hook and end with cta"
    assert types.count("chat") == 1, "need exactly one chat scene"
    need = "reveal" if v["kind"] == "photo" else "before_after"
    assert need in types, f"missing the {need} scene that shows the result"
    assert v["kind"] == "photo" or "reveal" not in types, "reveal is only for kind=photo"
    for s in sc:
        assert s.get("vo") and s.get("cap"), f"scene {s.get('type')} missing vo/cap"
        lim = 16 if s["type"] == "chat" else 13
        assert len(s["cap"].split()) <= lim, f"scene '{s['cap'][:40]}' has {len(s['cap'].split())} words: split it (max 9)"
    words = sum(len(s["cap"].split()) for s in sc)
    assert 28 <= words <= 62, f"{words} spoken words (need 36-54)"


def excerpt(text, n=150):
    t = " ".join(str(text).split())
    return t if len(t) <= n else t[:n - 3].rsplit(" ", 1)[0] + "..."


def instagram_version(script):
    """Same video with an Instagram ending: comment "AI Prompt" -> the agent sends the prompt by DM (ig_dm.py)."""
    out = copy.deepcopy(script)
    out["scenes"][-1].update(LANG["ig_cta"])
    return out


def instagram_caption(text):
    """The caption always asks for the comment, never says the prompt is already in the comments."""
    lines = [l for l in str(text or "").splitlines() if not re.search(r"in the comments|comment mein|prompt.*👇", l, re.I)]
    body = "\n".join(lines).strip()
    if LANG["ig_hint"] in body:
        return body
    i = next((k for k, l in enumerate(lines) if l.strip().startswith("#")), len(lines))
    return "\n".join(lines[:i] + [LANG["ig_hint"]] + lines[i:]).strip()


def produce(job, trending=None):
    """Returns (script, flagged_issues). Flagged issues are shown to you on Telegram before approval."""
    script, issues, good, good_issues = None, None, None, None
    rounds = CFG["production"]["max_fact_check_rounds"] + 1
    for attempt in range(rounds + 1):
        strip = attempt == rounds          # last round: remove the disputed claims instead of rewriting them
        if strip and not (issues and good):
            break
        try:
            script = write(job, issues, good, strip=True) if strip else write(job, issues, script)
            validate(script)
        except (AssertionError, KeyError, TypeError) as e:
            log.warning("script shape invalid (%s), rewriting", e)
            if strip:
                break                       # keep the last valid draft
            issues = [{"claim": "format", "problem": str(e), "fix": "follow the JSON schema exactly"}]
            continue
        good = script
        fc = fact_check(script)
        if fc.get("pass"):
            script["sources"] = list(dict.fromkeys((script.get("sources") or []) + (fc.get("sources") or [])))[:4]
            issues = None
            break
        issues = fc.get("issues") or [{"claim": "?", "problem": "fact check failed", "fix": "re-verify"}]
        good_issues = issues
        log.info("fact check round %d%s failed: %s", attempt + 1, " (claims removed)" if strip else "", issues)
    if good is None:
        raise RuntimeError("could not produce a valid script")
    script = good
    if issues and issues is not good_issues:   # last attempt was a format error: report the last real fact issues
        issues = good_issues
    validate(script)
    script["title_options"] = title_options(script)
    script["title"] = pick_title(script, job.get("topic", ""), trending)
    for s in script["scenes"]:
        if s["type"] == "chat":
            photo = script["visuals"]["kind"] == "photo"
            s["answer"] = "" if photo else demo_answer(s["prompt"])      # photo: the picture is the answer
            answer = s["answer"]
    for s in script["scenes"]:
        if s["type"] == "before_after":
            s["after"] = excerpt(answer)                                 # the result on screen is the AI's real answer
    return script, issues
