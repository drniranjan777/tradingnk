"""
Saari settings yahan hain. Pehle yahi file edit karein.

SECRETS (API keys, Telegram token) yahan NAHI likhne — woh `.env` file me jaate hain.
`.env.example` ko copy karke `.env` banayein aur usme apni keys bharein.
`.env` kabhi kisi ko mat bhejein / git me commit mat karein (.gitignore me pehle se hai).
"""
import os
from pathlib import Path

ENV_PATH = Path(__file__).with_name(".env")


def _load_dotenv():
    """Chhota, bina-dependency .env loader. config.py ke bagal wali `.env` padhta hai.
    Asli OS environment variable ko priority milti hai (.env usko override nahi karta)."""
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
# Groww Cloud > API Keys page se banayein. TOTP flow sabse aasaan hai (roz approve nahi karna padta).
GROWW_API_KEY = _env("GROWW_API_KEY")        # TOTP token (ya API key)
GROWW_TOTP_SECRET = _env("GROWW_TOTP_SECRET")   # TOTP secret. API key+secret flow ho to neeche wala bharein
GROWW_API_SECRET = _env("GROWW_API_SECRET")     # sirf API key + secret flow ke liye

# ---------------- Telegram alerts (from .env) ----------------
# @BotFather se bot banayein -> token milega. Bot ko ek message bhejein, phir README dekh kar chat id nikalein.
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _env("TELEGRAM_CHAT_ID")
CONFIRM_TIMEOUT_SEC = 90          # itne second me confirm nahi kiya to trade skip

# ---------------- Web dashboard (optional) ----------------
# Monitoring + start/stop panel. Password .env me rakhein.
DASHBOARD_PASSWORD = _env("DASHBOARD_PASSWORD")       # login password (khaali = dashboard band)
DASHBOARD_SECRET = _env("DASHBOARD_SECRET")           # session cookie secret (koi lamba random string)
DASHBOARD_HOST = _env("DASHBOARD_HOST", "0.0.0.0")    # 0.0.0.0 = public; 127.0.0.1 = sirf localhost
DASHBOARD_PORT = int(_env("DASHBOARD_PORT", "8080"))
# systemd service name jise dashboard start/stop karega (deploy/niftybot.service)
BOT_SERVICE = _env("BOT_SERVICE", "niftybot.service")

# ---------------- Mode ----------------
# True = PAPER TRADING (koi asli order nahi lagega). Kam se kam 2-3 hafte paper mode me chalayein.
# Safety: default PAPER. Live jaane ke liye .env me PAPER_MODE=false karein (ya yahan False).
PAPER_MODE = _env("PAPER_MODE", "true").strip().lower() not in ("false", "0", "no", "off")

_PLACEHOLDERS = {"", "YOUR_TOTP_TOKEN", "YOUR_TOTP_SECRET",
                 "YOUR_TELEGRAM_BOT_TOKEN", "YOUR_CHAT_ID"}


def require_secrets():
    """Bot start hone se pehle check: zaroori keys .env me bhari hain ya nahi.
    Khaali / placeholder mile to saaf error dega (growwapi ka cryptic crash nahi)."""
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
            "❌ Ye keys .env file me nahi bhari: " + ", ".join(missing) + "\n"
            "   Theek karein: .env.example ko copy karke .env banayein, phir apni keys bharein.\n"
            "   (Windows:  copy .env.example .env )")


# ---------------- .env update (dashboard admin ke liye) ----------------
# Sirf ye keys dashboard se badli ja sakti hain (safety).
WRITABLE_KEYS = ("GROWW_API_KEY", "GROWW_TOTP_SECRET", "GROWW_API_SECRET",
                 "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")


def key_status():
    """Har writable key 'set hai ya nahi' (value kabhi expose nahi karte)."""
    return {k: (str(globals().get(k, "")).strip() not in _PLACEHOLDERS) for k in WRITABLE_KEYS}


def update_env(updates: dict):
    """.env me di gayi keys update/add karo (baaki lines + comments waise hi rahein),
    aur is live process ki config bhi turant update karo. Value kabhi log nahi karte.
    Sirf WRITABLE_KEYS allowed. Newline injection se bachne ke liye value saaf karte hain."""
    clean = {}
    for k, v in updates.items():
        if k not in WRITABLE_KEYS:
            raise ValueError(f"'{k}' update allowed nahi hai")
        v = str(v).replace("\r", " ").replace("\n", " ").strip()
        if v == "":
            continue                      # khaali field = us key ko haath mat lagao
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
        os.chmod(ENV_PATH, 0o600)         # sirf owner padh sake
    except Exception:
        pass
    # live process update (next bot restart tak bot process purani keys use karega)
    for k, v in clean.items():
        os.environ[k] = v
        globals()[k] = v
    return list(clean.keys())

# ---------------- Strategy: 5-min EMA crossover + RSI ----------------
CANDLE_MINUTES = 5
EMA_FAST = 9
EMA_SLOW = 21
RSI_PERIOD = 14
RSI_CALL_MIN = 55                 # CALL ke liye RSI isse upar
RSI_PUT_MAX = 45                  # PUT ke liye RSI isse neeche
MIN_EMA_GAP_POINTS = 3            # fast/slow EMA ka gap kam se kam itna (sideways filter)

# ---------------- Timing (IST) ----------------
ENTRY_START = "09:30"             # pehle 15 min ka shor-sharaba chhod dete hain
ENTRY_END = "14:30"               # iske baad naya trade nahi
EXPIRY_DAY_ENTRY_END = "13:00"    # expiry wale din jaldi band
SQUARE_OFF = "15:15"              # khuli position yahan zaroor band

# ---------------- Contract selection ----------------
STRIKE_STEP = 50                  # Nifty strikes 50 ke gap me
STRIKE_OFFSET = 0                 # 0 = ATM, 1 = ek strike ITM, -1 = ek strike OTM
SKIP_EXPIRY_DAY_CONTRACT = True   # expiry ke din agle hafte ka contract lo (theta/gamma risk kam)
LOTS = 1                          # kitne lot. Lot size Groww instrument list se automatic aata hai
FALLBACK_LOT_SIZE = 65            # agar lot size na mile tab (NSE badalta rehta hai, check karte rahein)

# ---------------- Risk management ----------------
SL_PCT = 0.25                     # premium 25% gira to exit
TARGET_PCT = 0.50                 # premium 50% badha to exit (1:2 risk-reward)
TRAIL_AFTER_PCT = 0.25            # premium 25% upar jaane par SL ko entry (cost) par le aao
MAX_TRADES_PER_DAY = 2
MAX_DAILY_LOSS_RS = 3000          # din ka loss isse zyada hua to bot naye trade band kar dega
MAX_PREMIUM_RS = 400              # isse mehenga premium ho to trade skip
MAX_PRICE_DRIFT_PCT = 0.10        # alert aur confirm ke beech premium 10% se zyada hila to skip
ENTRY_LIMIT_BUFFER_PCT = 0.01     # entry limit price = LTP + 1%
ENTRY_FILL_WAIT_SEC = 30          # itne second me fill nahi hua to order cancel

POLL_SEC = 5                      # kitni der me price check karein
