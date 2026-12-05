"""Script agent + Fact-check agent. Output is a scene list the video engine renders directly."""
from .common import CFG, LANG, log, jdump
from . import gemini

C = CFG["channel"]

SCHEMA = """Write everything in {lang}.
Return JSON:
{
 "titles": ["5 different YouTube titles, see TITLE RULES"],
 "cover_text": "THUMBNAIL text: 2-5 words, max 24 chars, the RESULT or PAIN in huge letters, wrap the 1-2 strongest words in *stars* (e.g. 'Studio *audio* FREE', 'Zero *interview* calls?')",
 "cover_emoji": "one emoji that shows the result",
 "description": "4-6 lines: what the viewer learns, the steps in short, then 'Source:' line naming the official page(s)",
 "tags": ["8-12 tags"],
 "ig_caption": "Instagram caption: 3-4 lines + '{ig_hint}' + 6-10 hashtags",
 "full_prompt": "the COMPLETE copy-paste prompt the viewer should use (can be long, 40-120 words, with [brackets] for parts they fill in). Empty string only if the topic truly has no prompt",
 "sources": ["official URLs backing the claims"],
 "scenes": [ ...10 to 15 scene objects... ]
}
Every scene has "type", "vo" and "cap":
 - {vo_rule}
 - {cap_rule}
Scene types (use the exact fields):
 {"type":"hook","title":"max 22 chars, CAPS ok","icon":"one emoji","badge":"max 24 chars (pain/curiosity)"}
 {"type":"statement","title":"max 30 chars, wrap 1-2 key words in *stars* to highlight","sub":"max 34 chars","stamp":"max 8 chars or empty","icon":"one emoji matching the point"}
 {"type":"step","pill":"STEP 1","title":"max 44 chars","chips":[{"icon":"emoji","label":"max 14 chars","tag":"max 8 chars"}]}   (1-3 chips)
 {"type":"chat","pill":"STEP 2","prompt":"short version of the prompt as typed, max 180 chars, asks for a SHORT answer","note":"max 34 chars tip"}
 {"type":"prompt_card","pill":"{copy}","title":"max 28 chars","text":"the full_prompt (or its key part, max 320 chars)"}
 {"type":"before_after","pill":"RESULT","before":"max 70 chars","after":"max 110 chars, wrap numbers/keywords in *stars*"}
 {"type":"checklist","pill":"STEP 3","title":"max 34 chars","items":["max 34 chars", "...3 to 4 items"]}
 {"type":"cta","title":"max 26 chars with *stars*","button":"FOLLOW","sub":"max 34 chars"}
TITLE RULES (the title decides if people tap; write 5, each in a different style):
- Lead with the viewer's PROBLEM or the RESULT they get, never with the tool name. Tool name at the end or left out.
  Bad: "Create Viral Talking Videos with Free Hedra AI". Good: "Make Any Photo Talk in 10 Seconds (Free)".
- The hook words must be in the first 40 characters (phones cut the rest). 30-60 characters, then " #shorts".
- Concrete: a number, a time ("in 10 seconds"), "free", or a before→after. Simple words a student uses.
- Styles to cover across the 5: pain question ("Voice notes sound bad?..."), result + time, "Stop doing X",
  hidden/secret feature, comparison or "nobody tells you". Max one emoji, no ALL-CAPS title, no false promises.
CONTENT RULES (the viewer must be able to DO it after watching, nothing left out):
- First scene = hook, last = cta. Total spoken words 110-170 (about 45-75 seconds).
- PACE: fast cuts. Each scene's "vo" is ONE short line of 6-12 words (chat and prompt_card scenes up to 20).
  If a point needs more words, split it into two scenes. Never keep one screen for a long sentence.
- Give COMPLETE steps: where to open the tool (app/website name), exactly what to type or tap, what they will get,
  one pro tip, and one common mistake to avoid. No teaser-style gaps, no "aur bhi hai" without saying it.
- If there is a prompt, include BOTH a "chat" demo scene and a "prompt_card" scene showing the full prompt.
- The cta scene "vo"/"cap" must say the full prompt is in the comments, e.g. {cta_example}
  (skip only if full_prompt is empty).
- The first line of vo must deliver the hook in under 3 seconds. No intro, no "namaste", no channel name in vo.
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
    prompt = f"""You write viral, COMPLETE 45-75 second Shorts for "{C['name']}" ({C['tagline']}).
Audience: {C['audience']}.
Topic: {job['topic']}
Hook to use (adapt lightly): {job.get('hook')}  [type: {job.get('hook_type')}]
Angle: {job.get('angle', '')}
Structure: hook -> promise/payoff -> 3-4 complete steps (chat demo + prompt_card when there is a prompt) -> result
-> pro tip / mistake to avoid -> cta. Fast and punchy, but complete: the viewer can do it right after watching.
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

Script: {jdump({'titles': title_options(script), 'cover_text': script.get('cover_text'), 'scenes': [{k: v for k, v in s.items() if k != 'vo'} for s in script['scenes']]})}

Return ONLY JSON: {{"pass": true/false, "issues": [{{"claim": "...", "problem": "...", "fix": "..."}}], "sources": ["urls"]}}
pass=false for claims that are false or outdated, and for any specific claim (price, limit, "new" feature,
version) you are not highly confident is true today."""
    return gemini.as_dict(gemini.ask_json(prompt, search=True, temperature=0.1))


def demo_answer(prompt):
    """The chat demo shows a REAL answer: we actually run the prompt."""
    ans = gemini.text(prompt + "\n\n(Answer in under 45 words. Plain text, no markdown.)", temperature=0.4)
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
concrete numbers/time/free, curiosity that the video really pays off, simple words. Punish titles that start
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
    assert len(str(script["cover_text"]).replace("*", "")) <= 34, "cover_text too long (max 24 chars)"
    sc = script.get("scenes") or []
    assert 8 <= len(sc) <= 16, f"{len(sc)} scenes (need 10-15)"
    assert sc[0]["type"] == "hook" and sc[-1]["type"] == "cta", "must start with hook and end with cta"
    for s in sc:
        assert s.get("vo") and s.get("cap"), f"scene {s.get('type')} missing vo/cap"
        lim = 26 if s["type"] in ("chat", "prompt_card") else 18
        assert len(s["cap"].split()) <= lim, f"scene '{s['cap'][:40]}' has {len(s['cap'].split())} words: split it (max 12)"
    words = sum(len(s["cap"].split()) for s in sc)
    assert 90 <= words <= 190, f"{words} spoken words (need 110-170)"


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
            s["answer"] = demo_answer(s["prompt"])
    return script, issues
