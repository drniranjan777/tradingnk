"""
All settings live here. Edit this file first.

SECRETS (API keys, Telegram token) do NOT go here — they go in the `.env` file.
Copy `.env.example` to `.env` and fill in your keys there.
Never share `.env` or commit it to git (it is already in .gitignore).
"""
import os
from pathlib import Path

ENV_PATH = Path(__file__).with_name(".env")


def _load_dotenv():
    """Tiny, dependency-free .env loader. Reads the `.env` next to config.py.
    A real OS environment variable takes priority (.env does not override it)."""
    if not ENV_PATH.exists():
        return
    for raw in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, val)


_load_dotenv()


def _env(name, default=""):
    return os.environ.get(name, default)


# ---------------- Groww API (from .env) ----------------
# Create on the Groww Cloud > API Keys page. The TOTP flow is easiest (no daily approval).
GROWW_API_KEY = _env("GROWW_API_KEY")        # TOTP token (or API key)
GROWW_TOTP_SECRET = _env("GROWW_TOTP_SECRET")   # TOTP secret. For the API key+secret flow, fill the one below instead
GROWW_API_SECRET = _env("GROWW_API_SECRET")     # only for the API key + secret flow

# ---------------- Telegram alerts (from .env) ----------------
# Create a bot via @BotFather -> you get a token. Send the bot a message, then get the chat id (see README).
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")
CONFIRM_TIMEOUT_SEC = 90          # if not confirmed within this many seconds, skip the trade

# ---------------- Web dashboard (optional) ----------------
# Monitoring + start/stop panel. Keep the password in .env.
DASHBOARD_PASSWORD = _env("DASHBOARD_PASSWORD")       # login password (empty = dashboard disabled)
DASHBOARD_SECRET = _env("DASHBOARD_SECRET")           # session cookie secret (any long random string)
DASHBOARD_HOST = _env("DASHBOARD_HOST", "0.0.0.0")    # 0.0.0.0 = public; 127.0.0.1 = localhost only
DASHBOARD_PORT = int(_env("DASHBOARD_PORT", "8080"))
# systemd service name the dashboard will start/stop (deploy/niftybot.service)
BOT_SERVICE = _env("BOT_SERVICE", "niftybot.service")

# ---------------- Mode ----------------
# True = PAPER TRADING (no real orders placed). Run in paper mode for at least 2-3 weeks.
# Safety: default is PAPER. To go live, set PAPER_MODE=false in .env (or False here).
PAPER_MODE = _env("PAPER_MODE", "true").strip().lower() not in ("false", "0", "no", "off")

_PLACEHOLDERS = {"", "YOUR_TOTP_TOKEN", "YOUR_TOTP_SECRET",
                 "YOUR_TELEGRAM_BOT_TOKEN", "YOUR_CHAT_ID"}


def require_secrets():
    """Before the bot starts, check that the required keys are present in .env.
    If any are empty/placeholder, give a clear error (not growwapi's cryptic crash)."""
    needs_groww_secret = GROWW_TOTP_SECRET if not GROWW_API_SECRET else GROWW_API_SECRET
    checks = {
        "GROWW_API_KEY": GROWW_API_KEY,
        "GROWW_TOTP_SECRET / GROWW_API_SECRET": needs_groww_secret,
        "TELEGRAM_BOT_TOKEN": TELEGRAM_BOT_TOKEN,
        "TELEGRAM_CHAT_ID": TELEGRAM_CHAT_ID,
    }
    missing = [name for name, val in checks.items() if str(val).strip() in _PLACEHOLDERS]
    if missing:
        raise SystemExit(
            "❌ These keys are not set in the .env file: " + ", ".join(missing) + "\n"
            "   Fix: copy .env.example to .env, then fill in your keys.\n"
            "   (Windows:  copy .env.example .env )")


# ---------------- .env update (for the dashboard admin) ----------------
# Only these keys can be changed from the dashboard (safety).
WRITABLE_KEYS = ("GROWW_API_KEY", "GROWW_TOTP_SECRET", "GROWW_API_SECRET",
                 "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")


def key_status():
    """For each writable key, whether it is 'set' or not (the value is never exposed)."""
    return {k: (str(globals().get(k, "")).strip() not in _PLACEHOLDERS) for k in WRITABLE_KEYS}


def update_env(updates: dict):
    """Update/add the given keys in .env (other lines + comments stay as they are),
    and also update this live process's config immediately. The value is never logged.
    Only WRITABLE_KEYS are allowed. Values are sanitized to prevent newline injection."""
    clean = {}
    for k, v in updates.items():
        if k not in WRITABLE_KEYS:
            raise ValueError(f"updating '{k}' is not allowed")
        v = str(v).replace("\r", " ").replace("\n", " ").strip()
        if v == "":
            continue                      # empty field = leave that key untouched
        clean[k] = v
    if not clean:
        return []

    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    seen, out = set(), []
    for ln in lines:
        s = ln.strip()
        if s and not s.startswith("#") and "=" in s and s.split("=", 1)[0].strip() in clean:
            key = s.split("=", 1)[0].strip()
            out.append(f"{key}={clean[key]}")
            seen.add(key)
        else:
            out.append(ln)
    for k, v in clean.items():
        if k not in seen:
            out.append(f"{k}={v}")

    tmp = str(ENV_PATH) + ".tmp"
    Path(tmp).write_text("\n".join(out) + "\n", encoding="utf-8")
    os.replace(tmp, ENV_PATH)
    try:
        os.chmod(ENV_PATH, 0o600)         # owner-only read
    except Exception:
        pass
    # update the live process (the bot process keeps old keys until it restarts)
    for k, v in clean.items():
        os.environ[k] = v
        globals()[k] = v
    return list(clean.keys())

# ---------------- Strategy: 5-min EMA crossover + RSI ----------------
CANDLE_MINUTES = 5
EMA_FAST = 9
EMA_SLOW = 21
RSI_PERIOD = 14
RSI_CALL_MIN = 55                 # for CALL, RSI must be above this
RSI_PUT_MAX = 45                  # for PUT, RSI must be below this
MIN_EMA_GAP_POINTS = 3            # minimum fast/slow EMA gap (sideways filter)

# ---------------- Timing (IST) ----------------
ENTRY_START = "09:30"             # skip the noisy first 15 minutes
ENTRY_END = "14:30"               # no new trades after this
EXPIRY_DAY_ENTRY_END = "13:00"    # stop earlier on expiry day
SQUARE_OFF = "15:15"              # any open position is force-closed here

# ---------------- Contract selection ----------------
STRIKE_STEP = 50                  # Nifty strikes are 50 apart
STRIKE_OFFSET = 0                 # 0 = ATM, 1 = one strike ITM, -1 = one strike OTM
SKIP_EXPIRY_DAY_CONTRACT = True   # on expiry day, take next week's contract (less theta/gamma risk)
LOTS = 1                          # number of lots. Lot size comes automatically from the Groww instrument list
FALLBACK_LOT_SIZE = 65            # used if lot size isn't found (NSE changes it; keep checking)

# ---------------- Risk management ----------------
SL_PCT = 0.25                     # exit if premium drops 25%
TARGET_PCT = 0.50                 # exit if premium rises 50% (1:2 risk-reward)
TRAIL_AFTER_PCT = 0.25            # when premium is 25% up, move SL to entry (cost)
MAX_TRADES_PER_DAY = 2
MAX_DAILY_LOSS_RS = 3000          # if the day's loss exceeds this, the bot stops taking new trades
MAX_PREMIUM_RS = 400              # skip the trade if the premium is pricier than this
MAX_PRICE_DRIFT_PCT = 0.10        # if premium moves >10% between alert and confirm, skip
ENTRY_LIMIT_BUFFER_PCT = 0.01     # entry limit price = LTP + 1%
ENTRY_FILL_WAIT_SEC = 30          # if not filled within this many seconds, cancel the order

POLL_SEC = 5                      # how often to check the price
