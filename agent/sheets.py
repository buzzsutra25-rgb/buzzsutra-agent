"""Google Sheet = the agent's database and your dashboard. One tab per table, row 1 = headers."""
from urllib.parse import quote
from .common import env, http, retry
from .google_auth import headers

API = "https://sheets.googleapis.com/v4/spreadsheets"

TABLES = {
    "Channels":   ["channel_id", "lang", "title", "subscribers", "median_views", "source", "added", "last_scanned"],
    "Outliers":   ["video_id", "channel_id", "channel", "title", "views", "channel_median", "ratio",
                   "published", "found_on", "hook_done", "source"],
    "HookBank":   ["video_id", "hook_line", "onscreen_text", "hook_type", "topic", "why_it_works", "ratio", "added"],
    "ContentMap": ["topic", "category", "status", "job_id", "date", "hook_type", "verdict", "ratio"],
    "Ideas":      ["idea_id", "topic", "hook", "hook_type", "source_job", "priority", "used", "added"],
    "Posts":      ["job_id", "created", "topic", "category", "hook_type", "hook", "is_remake", "title",
                   "description", "tg_message_id", "tg_file_id", "status", "slot", "yt_id", "ig_id",
                   "posted_at", "yt_views", "yt_avg_view_pct", "yt_likes", "yt_shares", "yt_subs",
                   "ig_views", "ig_saves", "ig_shares", "ratio", "verdict", "checked_at", "notes"],
    "Lessons":    ["date", "job_id", "lesson", "evidence"],
    "Insights":   ["date", "channel", "lang", "subscribers", "median_views", "outliers", "best_video", "best_views",
                   "best_ratio", "hooks_seen", "summary"],
    "State":      ["key", "value"],
}


class Sheet:
    def __init__(self, sheet_id=None):
        self.id = sheet_id or env("SHEET_ID")
        self._ensure_tabs()

    # --- low level
    @retry()
    def _get(self, rng):
        r = http("GET", f"{API}/{self.id}/values/{quote(rng)}", headers=headers()).json()
        return r.get("values", [])

    @retry()
    def _put(self, rng, rows):
        http("PUT", f"{API}/{self.id}/values/{quote(rng)}", params={"valueInputOption": "RAW"},
             headers=headers(), json={"values": rows})

    @retry()
    def _append(self, tab, rows):
        http("POST", f"{API}/{self.id}/values/{quote(tab + '!A1')}:append",
             params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
             headers=headers(), json={"values": rows})

    def _ensure_tabs(self):
        meta = http("GET", f"{API}/{self.id}", params={"fields": "sheets.properties.title"}, headers=headers()).json()
        have = {s["properties"]["title"] for s in meta.get("sheets", [])}
        missing = [t for t in TABLES if t not in have]
        if missing:
            http("POST", f"{API}/{self.id}:batchUpdate", headers=headers(), json={
                "requests": [{"addSheet": {"properties": {"title": t}}} for t in missing]})
        for t in TABLES:
            head = self._get(f"{t}!1:1")
            if not head or head[0] != TABLES[t]:
                self._put(f"{t}!A1", [TABLES[t]])

    # --- table API
    def rows(self, tab):
        vals = self._get(f"{tab}!A1:AZ")
        if not vals:
            return []
        head = vals[0]
        out = []
        for i, v in enumerate(vals[1:], start=2):
            d = {h: (v[j] if j < len(v) else "") for j, h in enumerate(head)}
            d["_row"] = i
            out.append(d)
        return out

    def add(self, tab, items):
        if isinstance(items, dict):
            items = [items]
        if items:
            self._append(tab, [[str(it.get(h, "")) for h in TABLES[tab]] for it in items])

    def update(self, tab, row, changes):
        """row = dict from rows() (has _row). Writes the whole row back."""
        row.update(changes)
        self._put(f"{tab}!A{row['_row']}", [[str(row.get(h, "")) for h in TABLES[tab]]])

    def find(self, tab, key, value):
        return next((r for r in self.rows(tab) if str(r.get(key)) == str(value)), None)

    # --- tiny key/value store
    def get_state(self, key, default=""):
        r = self.find("State", "key", key)
        return r["value"] if r else default

    def set_state(self, key, value):
        r = self.find("State", "key", key)
        if r:
            self.update("State", r, {"value": value})
        else:
            self.add("State", {"key": key, "value": value})
