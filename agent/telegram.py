"""Telegram bot: previews with ✅/❌/🔁 buttons, reports, and Telegram as free video storage."""
import json
from .common import env, http, retry

API = "https://api.telegram.org/bot{t}/{m}"


def _url(method):
    return API.format(t=env("TELEGRAM_BOT_TOKEN"), m=method)


@retry()
def call(method, files=None, **params):
    if files:
        r = http("POST", _url(method), data=params, files=files, timeout=600)
    else:
        r = http("POST", _url(method), json=params)
    return r.json()["result"]


def chat_id():
    return env("TELEGRAM_CHAT_ID")


def send(text):
    # Telegram caps messages at 4096 chars
    for i in range(0, len(text), 3900):
        call("sendMessage", chat_id=chat_id(), text=text[i:i + 3900], disable_web_page_preview=True)


def send_preview(job_id, video_path, caption, auto=False):
    if auto:  # auto-post mode: one button to stop it before the slot
        kb = {"inline_keyboard": [[{"text": "🛑 Don't post this", "callback_data": f"stop:{job_id}"}]]}
    else:
        kb = {"inline_keyboard": [[
            {"text": "✅ Approve", "callback_data": f"ok:{job_id}"},
            {"text": "❌ Reject", "callback_data": f"no:{job_id}"},
            {"text": "🔁 Redo", "callback_data": f"redo:{job_id}"},
        ]]}
    with open(video_path, "rb") as f:
        res = call("sendVideo", files={"video": f}, chat_id=chat_id(), caption=caption[:1000],
                   supports_streaming="true", reply_markup=json.dumps(kb))
    return res["message_id"], res["video"]["file_id"]


def send_file(path, caption="", kind="audio"):
    method = {"audio": "sendAudio", "video": "sendVideo", "photo": "sendPhoto"}[kind]
    with open(path, "rb") as f:
        call(method, files={kind: f}, chat_id=chat_id(), caption=caption[:1000])


def send_photo(path, caption=""):
    """Returns the file_id of the largest size (Telegram keeps it, so posting can fetch it later)."""
    with open(path, "rb") as f:
        res = call("sendPhoto", files={"photo": f}, chat_id=chat_id(), caption=caption[:1000])
    return res["photo"][-1]["file_id"]


def send_video(path, caption=""):
    """Returns the file_id, so posting can fetch the video later."""
    with open(path, "rb") as f:
        return call("sendVideo", files={"video": f}, chat_id=chat_id(), caption=caption[:1000],
                    supports_streaming="true")["video"]["file_id"]


def updates(offset):
    return call("getUpdates", offset=offset, timeout=0, allowed_updates=["callback_query"])


def answer(callback_id, text):
    try:
        call("answerCallbackQuery", callback_query_id=callback_id, text=text)
    except Exception:
        pass  # old callbacks expire; harmless


def mark(message_id, label):
    try:
        call("editMessageReplyMarkup", chat_id=chat_id(), message_id=message_id,
             reply_markup=json.dumps({"inline_keyboard": [[{"text": label, "callback_data": "noop"}]]}))
    except Exception:
        pass


def download(file_id, dest):
    """Bot API downloads files up to 20 MB — our Shorts are ~8 MB."""
    path = call("getFile", file_id=file_id)["file_path"]
    r = http("GET", f"https://api.telegram.org/file/bot{env('TELEGRAM_BOT_TOKEN')}/{path}", timeout=600)
    open(dest, "wb").write(r.content)
    return dest
