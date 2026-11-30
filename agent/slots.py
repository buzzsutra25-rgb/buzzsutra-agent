"""Posting slots: the next free time an approved video goes out."""
import datetime as dt
from .common import CFG, now


def next_slot(taken):
    base = now()
    for day in range(0, 4):
        d = (base + dt.timedelta(days=day)).date()
        for s in CFG["posting"]["slots"]:
            h, m = map(int, s.split(":"))
            t = dt.datetime(d.year, d.month, d.day, h, m, tzinfo=base.tzinfo)
            if t > base and t.isoformat(timespec="minutes") not in taken:
                return t.isoformat(timespec="minutes")
    return (base + dt.timedelta(hours=1)).isoformat(timespec="minutes")


def taken_slots(sheet):
    return {p["slot"] for p in sheet.rows("Posts") if p["status"] in ("approved", "posted")}
