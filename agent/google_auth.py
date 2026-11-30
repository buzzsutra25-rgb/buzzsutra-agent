"""One OAuth refresh token (created once with tools/get_google_token.py) covers YouTube, Analytics and Sheets."""
import time
from .common import env, http

_cache = {"token": None, "exp": 0}

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",  # post comments
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/spreadsheets",
]


def access_token():
    if _cache["token"] and time.time() < _cache["exp"] - 60:
        return _cache["token"]
    r = http("POST", "https://oauth2.googleapis.com/token", data={
        "client_id": env("GOOGLE_CLIENT_ID"),
        "client_secret": env("GOOGLE_CLIENT_SECRET"),
        "refresh_token": env("GOOGLE_REFRESH_TOKEN"),
        "grant_type": "refresh_token",
    }).json()
    _cache.update(token=r["access_token"], exp=time.time() + r.get("expires_in", 3600))
    return _cache["token"]


def headers():
    return {"Authorization": f"Bearer {access_token()}"}
