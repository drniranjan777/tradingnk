# Ubuntu server par deploy (systemd)

Bot ko roz subah 09:10 IST par apne aap chalu karna hai, aur 3:30 par ye khud band ho jaata hai.
Neeche steps Ubuntu (20.04 / 22.04 / 24.04) ke liye hain.

> ⚠️ **Static IP:** Groww API (SEBI algo rules) ke liye aapko server ka **fixed public IP**
> Groww ki API settings me register karna pad sakta hai. Live jaane se pehle ye zaroor check karein.
> India region (jaise Mumbai) ka VPS lena behtar — latency kam, compliance aasaan.

---

## 1. Code + Python setup

```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip git
# code server par laayein (git clone, ya apne PC se scp)
cd ~/nifty_bot
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

## 2. Keys (.env) — kabhi git me nahi

```bash
cp .env.example .env
nano .env            # apni asli Groww + Telegram keys bharein
chmod 600 .env       # sirf aap padh sakein
```
`.env` bot ke **WorkingDirectory** me hi rakhein (config.py wahi se keys padhta hai).
Safety: pehle `PAPER_MODE=true` hi rakhein.

## 3. Ek baar test — sab theek hai?

```bash
. .venv/bin/activate
python -c "import config; config.require_secrets(); print('keys OK')"
python bot.py        # market hours me: alerts aane chahiye. Ctrl+C se roken.
```
(Chhutti/weekend ho to ye turant "market band" bol kar exit karega — ye theek hai.)

## 4. systemd service + timer

`deploy/niftybot.service` aur `deploy/niftybot.timer` me `User`, `WorkingDirectory`,
`ExecStart` ko apne path ke hisaab se **edit** karein (default: user `ubuntu`, path `/home/ubuntu/nifty_bot`).

```bash
sudo cp deploy/niftybot.service /etc/systemd/system/
sudo cp deploy/niftybot.timer   /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now niftybot.timer
```

Check:
```bash
systemctl status niftybot.timer     # agli baar kab chalega
systemctl list-timers niftybot*     # schedule
```

## 5. Aaj abhi manually chalu/test karna ho

```bash
sudo systemctl start niftybot.service      # abhi chalu (market hours me)
journalctl -u niftybot.service -f          # live logs dekho
sudo systemctl stop niftybot.service       # rokna ho to
```

## 6. Holidays

- **Weekend** apne aap skip (timer sirf Mon–Fri chalta hai, aur bot bhi khud check karta hai).
- **NSE holidays**: project root ke `nse_holidays.txt` me dates bharein (YYYY-MM-DD).
  Un dino bot chalu hoke turant exit ho jayega. List NSE ki official site se har saal update karein.

## 7. Zaroori baatein

- **Paper pehle**: server par bhi 2–3 hafte `PAPER_MODE=true` chalayein, phir hi `false`.
- **Live monitoring**: `journalctl -u niftybot.service` logs; errors/exits Telegram par bhi aate hain.
  Agar "🚨 EXIT FILL NAHI HUA" aaye to Groww app se position **khud turant** band karein.
- **Token**: har subah naya login apne aap hota hai (bot start par) — daily token expiry ki tension nahi.
- **Keys rotate**: deploy se pehle Groww key + Telegram token naye bana lein (purane kahin paste ho chuke ho to).
- **systemd purana** (v240 se neeche) ho to timer me `Asia/Kolkata` suffix na chale — tab server ka
  timezone IST karein (`sudo timedatectl set-timezone Asia/Kolkata`) aur suffix hata dein.
