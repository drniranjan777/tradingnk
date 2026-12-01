"""Telegram alerts + Confirm/Skip buttons (sirf 'requests' library use hoti hai)."""
import time

import requests

import config

_last_update_id = None


def _api():
    # token har call par config se lete hain, taaki dashboard se badalne par turant chale
    return f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}"


def send(text: str, buttons=None):
    payload = {"chat_id": config.TELEGRAM_CHAT_ID, "text": text}
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": [buttons]}
    try:
        r = requests.post(f"{_api()}/sendMessage", json=payload, timeout=10)
        return r.json().get("result", {}).get("message_id")
    except Exception as e:
        print(f"[Telegram error] {e}\n{text}")
        return None


def _drain_old_updates():
    """Purane button clicks ignore karne ke liye."""
    global _last_update_id
    try:
        r = requests.get(f"{_api()}/getUpdates", params={"timeout": 0}, timeout=10).json()
        for u in r.get("result", []):
            _last_update_id = u["update_id"]
    except Exception:
        pass


def ask_confirm(text: str, timeout_sec: int = None) -> bool:
    """Message bhejo, '✅ Trade lo' / '❌ Skip' ka wait karo. Timeout = Skip."""
    global _last_update_id
    timeout_sec = timeout_sec or config.CONFIRM_TIMEOUT_SEC
    _drain_old_updates()
    token = str(int(time.time()))
    send(text + f"\n\n⏳ {timeout_sec} sec me jawab dein",
         buttons=[{"text": "✅ Trade lo", "callback_data": f"yes:{token}"},
                  {"text": "❌ Skip", "callback_data": f"no:{token}"}])

    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        params = {"timeout": 10, "allowed_updates": '["callback_query"]'}
        if _last_update_id is not None:
            params["offset"] = _last_update_id + 1
        try:
            r = requests.get(f"{_api()}/getUpdates", params=params, timeout=20).json()
        except Exception:
            time.sleep(2)
            continue
        for u in r.get("result", []):
            _last_update_id = u["update_id"]
            cq = u.get("callback_query")
            if not cq or str(cq["message"]["chat"]["id"]) != str(config.TELEGRAM_CHAT_ID):
                continue
            action, _, t = cq.get("data", "").partition(":")
            if t != token:
                continue
            requests.post(f"{_api()}/answerCallbackQuery",
                          json={"callback_query_id": cq["id"]}, timeout=10)
            return action == "yes"
    send("⌛ Time out — trade skip kiya.")
    return False
