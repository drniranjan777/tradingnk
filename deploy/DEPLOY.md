# Deploy on an Ubuntu server (systemd)

The bot should start by itself every morning at 09:10 IST, and it exits on its own at 3:30.
The steps below are for Ubuntu (20.04 / 22.04 / 24.04).

> ⚠️ **Static IP:** For the Groww API (SEBI algo rules) you may need to register the server's
> **fixed public IP** in Groww's API settings. Be sure to check this before going live.
> A VPS in an India region (e.g. Mumbai) is better — lower latency, easier compliance.

---

## 1. Code + Python setup

```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip git
# get the code onto the server (git clone, or scp from your PC)
cd ~/nifty_bot
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

## 2. Keys (.env) — never in git

```bash
cp .env.example .env
nano .env            # fill in your real Groww + Telegram keys
chmod 600 .env       # readable only by you
```
Keep `.env` in the bot's **WorkingDirectory** (config.py reads the keys from there).
Safety: keep `PAPER_MODE=true` at first.

## 3. Quick test — is everything OK?

```bash
. .venv/bin/activate
python -c "import config; config.require_secrets(); print('keys OK')"
python bot.py        # during market hours: alerts should arrive. Stop with Ctrl+C.
```
(On a holiday/weekend it exits immediately saying "market closed" — that's expected.)

## 4. systemd service + timer

In `deploy/niftybot.service` and `deploy/niftybot.timer`, **edit** `User`, `WorkingDirectory`
and `ExecStart` to match your paths (default: user `ubuntu`, path `/home/ubuntu/nifty_bot`).

```bash
sudo cp deploy/niftybot.service /etc/systemd/system/
sudo cp deploy/niftybot.timer   /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now niftybot.timer
```

Check:
```bash
systemctl status niftybot.timer     # when it runs next
systemctl list-timers niftybot*     # schedule
```

## 5. To start/test it manually right now

```bash
sudo systemctl start niftybot.service      # start now (during market hours)
journalctl -u niftybot.service -f          # watch live logs
sudo systemctl stop niftybot.service       # to stop
```

## 6. Holidays

- **Weekends** are skipped automatically (the timer runs Mon–Fri only, and the bot also checks).
- **NSE holidays**: add the dates (YYYY-MM-DD) in `nse_holidays.txt` at the project root.
  On those days the bot starts and exits immediately. Update the list each year from NSE's official site.

## 7. Things to keep in mind

- **Paper first**: on the server too, run `PAPER_MODE=true` for 2–3 weeks before `false`.
- **Live monitoring**: `journalctl -u niftybot.service` logs; errors/exits also come to Telegram.
  If "🚨 EXIT NOT FILLED" arrives, close the position **yourself, immediately** from the Groww app.
- **Token**: a fresh login happens automatically every morning (on bot start) — no daily-token-expiry worries.
- **Rotate keys**: before deploying, generate new Groww key + Telegram token (if the old ones were pasted somewhere).
- **Old systemd** (below v240) doesn't support the `Asia/Kolkata` suffix in the timer — in that case set the
  server timezone to IST (`sudo timedatectl set-timezone Asia/Kolkata`) and remove the suffix.

---

# Web dashboard (optional)

Monitoring + start/stop panel. `dashboard.py` is a Flask app that reads `state.json` (written by the bot)
and the live Groww account, and starts/stops the bot via systemctl.

## 1. Set a password + secret (.env)
```bash
# STRONG password (it will be on a public URL). SECRET = any long random string.
python3 - <<'PY'
import secrets; print("DASHBOARD_SECRET=", secrets.token_hex(32), sep="")
PY
nano .env   # fill in DASHBOARD_PASSWORD=... and the DASHBOARD_SECRET=... from above
```
If `DASHBOARD_PASSWORD` is empty the dashboard won't run (safety).

## 2. Let the dashboard start/stop the bot (sudoers)
```bash
which systemctl                                   # check the path (usually /usr/bin/systemctl)
sudo cp deploy/niftybot-sudoers /etc/sudoers.d/niftybot
sudo chmod 440 /etc/sudoers.d/niftybot
sudo visudo -c                                    # syntax OK?
```
(In the file, change `ubuntu` to your username if it's different.)

## 3. Start the dashboard service
```bash
sudo cp deploy/niftydash.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now niftydash.service
systemctl status niftydash.service
```
You may need to open the port (if a firewall is on): `sudo ufw allow 8080/tcp`.
Now log in (with the password) at `http://<server-ip>:8080`.

## 4. ⚠️ HTTPS is required — don't send the password over plain HTTP
On a public IP, without HTTPS the password can be sniffed. Easiest: **Caddy** (auto-HTTPS).
You need a domain (e.g. `bot.example.com` -> server IP):
```bash
sudo apt install -y caddy
# /etc/caddy/Caddyfile:
#   bot.example.com {
#       reverse_proxy 127.0.0.1:8080
#   }
sudo systemctl restart caddy
```
Then set `DASHBOARD_HOST=127.0.0.1` in `.env` (the dashboard listens on localhost only; Caddy serves HTTPS outside).
If you have no domain, at least restrict port 8080 in the firewall to your own IP, or use an SSH tunnel.

## Using the dashboard
- **Green RUNNING / red STOPPED**, mode (PAPER/LIVE), today's P&L, trades, loss budget, clear cash.
- **Open position**: entry/SL/target/LTP/unrealized P&L.
- **▶ Start / ■ Stop** buttons. On Stop, any open position is squared off gracefully (SIGTERM).
- Recent trades table, last signal. The page refreshes itself every 3 sec.
