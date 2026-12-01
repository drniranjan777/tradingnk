# Nifty Options Semi-Auto Bot (Groww)

When a signal fires you get a Telegram alert with **✅ Take trade / ❌ Skip** buttons. The order is placed only when you tap ✅. Exits (SL, target, trailing and the 3:15 square-off) are handled by the bot, which notifies you.

## Strategy (option BUYING only, so risk stays limited)
| Item | Rule |
|---|---|
| Chart | Nifty spot, 5-min candle |
| CALL | 9 EMA crosses above 21 EMA, close above both EMAs, RSI > 55 |
| PUT | 9 EMA crosses below 21 EMA, close below both EMAs, RSI < 45 |
| Strike | ATM, nearest weekly expiry (on expiry day, next week's contract) |
| SL / Target | −25% / +50% of premium (1:2) |
| Trailing | when premium is +25%, SL is moved to entry price |
| Time | entry 9:30–2:30 (until 1:00 on expiry day), square-off at 3:15 |
| Limits | max 2 trades/day, max loss ₹3000, skip if premium > ₹400 |

All of these settings can be changed in `config.py`.

## Setup (one time)
1. Install **Python 3.10+**, then: `pip install -r requirements.txt`
2. **Create the keys file:** copy `.env.example` to `.env`, then fill in your keys there.
   On Windows: `copy .env.example .env`
   ⚠️ **Never share `.env` or commit it to git** (it's already in `.gitignore`). All settings (strategy, risk, timing) live in `config.py` — only the keys go in `.env`.
3. **Groww API:** F&O must be enabled on Groww. Get the Trading API subscription, then from Groww Cloud → API Keys create a **TOTP token + secret** and put them in `.env` as `GROWW_API_KEY` / `GROWW_TOTP_SECRET`.
   Under SEBI's new algo rules (from 1 April 2026), Groww may require a static IP or other registration. Follow whatever their API settings say.
4. **Telegram:**
   - @BotFather → `/newbot` → put the token in `.env` as `TELEGRAM_BOT_TOKEN`
   - Send your bot "hi", then open in a browser: `https://api.telegram.org/bot<TOKEN>/getUpdates` → take the number from `"chat":{"id":...}` and put it in `.env` as `TELEGRAM_CHAT_ID`
5. **Backtest:** `python backtest.py`. This gives an estimate over the last ~3 months. It does not include theta, slippage or IV effects.
6. **Paper trading:** keep `PAPER_MODE=true` in `.env` and run `python bot.py` every day (by ~9:10). Data is real but orders are simulated. Run it this way for **at least 2–3 weeks**.
7. Only once paper results look fine, set `PAPER_MODE=false` in `.env` and start with 1 lot.

## Keep the PC awake
The bot must run through the whole market session. Don't let the laptop sleep, or get a cheap cloud VPS (one with a static IP — that also suits the SEBI rule).

## Web Dashboard (optional)
There is a password-protected web panel (`dashboard.py`) to monitor + start/stop the bot.

**To run:** set `DASHBOARD_PASSWORD` (strong) and `DASHBOARD_SECRET` (any long random string) in `.env`, then `python dashboard.py` → open `http://<ip>:8080` in a browser. Full systemd steps for a server are in `deploy/DEPLOY.md`.

**What it shows:** RUNNING/STOPPED, PAPER/LIVE, today's P&L, trades, loss budget, Groww clear cash, open position (entry/SL/target/LTP/unrealized P&L), last signal, recent trades. The page auto-refreshes every 3 sec.

**Start/Stop:** the ▶ Start / ■ Stop buttons start/stop the bot via `systemctl`. On Stop, any open position is squared off first, then the bot exits.

**⚙ Settings (update keys):** you can change the Groww and Telegram keys from here.
- **Tick the `Change` box only for the key you want to edit** — every other key is left untouched. (This prevents browser autofill from accidentally overwriting other keys.)
- The current value is never shown (safety); you must re-enter the dashboard password to save.
- After changing, verify with **Test Telegram** / **Test Groww login**, then **Stop → Start** the bot so the new keys take effect.

**⚠️ Security:**
- On a public URL the password travels over plain HTTP — put it behind an **HTTPS reverse proxy (Caddy/nginx)** (Caddy steps are in `deploy/DEPLOY.md`).
- Tell your browser not to save/autofill passwords for this site (via the key icon in the address bar), so it doesn't fill the admin form on its own.

## Important cautions
- The first time you go live, keep the Groww app open and watch that orders are placed correctly and the SL is set.
- If "🚨 EXIT NOT FILLED" arrives on Telegram, close the position **yourself, immediately** from the Groww app.
- Some Groww SDK response fields (e.g. order status, average price) aren't fully documented. In the first week, be sure to watch the `[ORDER]` lines in the console.
- This is not a guaranteed-profit system. Per SEBI's study, most retail traders lose money in F&O. Only risk money you can afford to lose.
