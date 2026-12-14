"""Optional Telegram notifications for Don.

Set TELEGRAM_BOT_TOKEN in .env to turn them on. The chat to send to is
TELEGRAM_CHAT_ID if set; otherwise it is found automatically from the most
recent private message sent to the bot, and remembered.

Sending never raises: a notification problem must never stop someone
making their choice.
"""

import json
import logging
import os
import threading
import urllib.parse
import urllib.request

log = logging.getLogger("christmas.telegram")

TIMEOUT = 10


def token():
    return os.getenv("TELEGRAM_BOT_TOKEN", "").strip()


def configured_chat_id():
    return os.getenv("TELEGRAM_CHAT_ID", "").strip()


def enabled():
    return bool(token())


def _call(method, **params):
    api = os.getenv("TELEGRAM_API", "https://api.telegram.org").rstrip("/")
    url = f"{api}/bot{token()}/{method}"
    data = urllib.parse.urlencode(params).encode() if params else None
    with urllib.request.urlopen(url, data=data, timeout=TIMEOUT) as resp:
        body = json.loads(resp.read().decode())
    if not body.get("ok"):
        raise RuntimeError(body.get("description", "Telegram error"))
    return body["result"]


def find_chat():
    """Return (chat_id, name) of the latest private chat with the bot, or None."""
    updates = _call("getUpdates", limit=100)
    for upd in reversed(updates):
        msg = upd.get("message") or upd.get("edited_message") or {}
        chat = msg.get("chat") or {}
        if chat.get("type") == "private":
            name = " ".join(filter(None, [chat.get("first_name"), chat.get("last_name")]))
            return str(chat["id"]), name or chat.get("username", "")
    return None


def send(text, chat_id):
    """Send now and return None, or return an error message (never raises)."""
    if not enabled():
        return "Telegram isn't set up (no TELEGRAM_BOT_TOKEN in .env)."
    if not chat_id:
        return "No chat found yet. Send your bot a message in Telegram, then try again."
    try:
        _call("sendMessage", chat_id=chat_id, text=text, disable_web_page_preview="true")
        return None
    except Exception as exc:  # network, bad token, blocked bot...
        log.warning("Telegram send failed: %s", exc)
        return f"Telegram said: {exc}"


def send_in_background(text, get_chat_id):
    """Fire and forget, so picks are never slowed or broken by Telegram.

    get_chat_id is called in the background too, as it may need to ask
    Telegram which chat to use.
    """
    if not enabled():
        return

    def run():
        try:
            send(text, get_chat_id())
        except Exception as exc:
            log.warning("Telegram notification failed: %s", exc)

    threading.Thread(target=run, daemon=True).start()
