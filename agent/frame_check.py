"""Frame check: (1) exact layout check from the renderer, (2) Gemini looks at one still per scene."""
from .common import CFG, log
from . import gemini

PROMPT = """These are stills from a vertical YouTube Short (one per scene), in order.
Check each for visual defects only: text cut off or overlapping, unreadable text, broken/missing emoji boxes,
empty-looking scenes, garbled characters, misspelt words. Ignore style preferences.
Return JSON: {"ok": true/false, "problems": ["scene N: ..."]}"""


def check(render_result):
    problems = list(render_result.get("layout_problems") or [])
    if CFG["production"]["ai_frame_check"] and render_result.get("stills"):
        try:
            r = gemini.images_json(render_result["stills"], PROMPT)
            if not r.get("ok", True):
                problems += [f"AI: {p}" for p in r.get("problems", [])]
        except Exception as e:
            log.warning("AI frame check skipped: %s", e)
    return problems
