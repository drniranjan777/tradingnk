"""
Nifty options semi-auto bot.
Signal aata hai -> Telegram par alert + button -> aap ✅ dabate ho tabhi order lagta hai.
Exit (SL / target / trailing / 3:15 square-off) bot khud karta hai aur aapko batata hai.

Chalane ke liye:  python bot.py   (market khulne se pehle, ~9:10 par)
"""
import json
import os
import signal
import time
import traceback

import config
import strategy
import telegram_alert as tg
from groww_client import Groww, now_ist, tick

_HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(_HERE, "state.json")
TRADES_PATH = os.path.join(_HERE, "trades.jsonl")


def market_closed_today():
    """Weekend ya NSE holiday (nse_holidays.txt me listed) -> (True, reason)."""
    d = now_ist().date()
    if d.weekday() >= 5:
        return True, "weekend"
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nse_holidays.txt")
    try:
        with open(path, encoding="utf-8") as f:
            hols = {ln.strip() for ln in f if ln.strip() and not ln.lstrip().startswith("#")}
        if d.isoformat() in hols:
            return True, "NSE holiday"
    except FileNotFoundError:
        pass
    return False, ""


def hhmm(s):
    h, m = map(int, s.split(":"))
    return h * 60 + m


def minutes_now():
    n = now_ist()
    return n.hour * 60 + n.minute


class Bot:
    def __init__(self):
        self.api = Groww()
        self.pos = None             # khuli position ka dict
        self.trades = 0
        self.day_pnl = 0.0
        self.last_candle_time = None
        self.expiry_day = self.api.is_expiry_day()
        mode = "📝 PAPER MODE (asli order nahi)" if config.PAPER_MODE else "🔴 LIVE MODE"
        tg.send(f"🤖 Nifty bot start hua — {mode}\n"
                f"Strategy: 5-min EMA {config.EMA_FAST}/{config.EMA_SLOW} + RSI\n"
                f"SL {int(config.SL_PCT*100)}% | Target {int(config.TARGET_PCT*100)}% | "
                f"Max {config.MAX_TRADES_PER_DAY} trades | Max loss ₹{config.MAX_DAILY_LOSS_RS}"
                + ("\n⚠️ Aaj expiry day hai" if self.expiry_day else ""))
        self.started = now_ist()
        self.last_ltp = None
        self.last_signal = None
        self._stop = False
        self._save_state()

    # ---------------- dashboard state ----------------
    def _position_view(self):
        p = self.pos
        if not p:
            return None
        ltp = self.last_ltp
        upnl = round((ltp - p["entry"]) * p["qty"], 2) if ltp is not None else None
        return {k: p[k] for k in ("symbol", "qty", "entry", "sl", "target", "side", "trailed")} \
            | {"ltp": ltp, "upnl": upnl}

    def _save_state(self, running=True):
        data = {
            "running": running, "pid": os.getpid(),
            "mode": "PAPER" if config.PAPER_MODE else "LIVE",
            "updated": now_ist().isoformat(timespec="seconds"),
            "started": self.started.isoformat(timespec="seconds"),
            "expiry_day": self.expiry_day,
            "trades": self.trades, "max_trades": config.MAX_TRADES_PER_DAY,
            "day_pnl": round(self.day_pnl, 2), "max_daily_loss": config.MAX_DAILY_LOSS_RS,
            "remaining_budget": round(self.remaining_loss_budget(), 2),
            "position": self._position_view(), "last_signal": self.last_signal,
        }
        try:
            tmp = STATE_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, STATE_PATH)   # atomic
        except Exception as e:
            print(f"[state] save failed: {e}")

    def _log_trade(self, p, exit_px, why, pnl):
        rec = {"time": now_ist().isoformat(timespec="seconds"), "symbol": p["symbol"],
               "side": p["side"], "qty": p["qty"], "entry": p["entry"],
               "exit": round(exit_px, 2), "reason": why, "pnl": round(pnl, 2)}
        try:
            with open(TRADES_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception as e:
            print(f"[trades] log failed: {e}")

    # ---------------- entry ----------------
    def can_enter(self):
        t = minutes_now()
        end = config.EXPIRY_DAY_ENTRY_END if self.expiry_day else config.ENTRY_END
        return (self.pos is None and hhmm(config.ENTRY_START) <= t <= hhmm(end)
                and self.trades < config.MAX_TRADES_PER_DAY
                and self.day_pnl > -config.MAX_DAILY_LOSS_RS)

    def check_signal(self):
        df = self.api.nifty_candles_today()
        if df.empty:
            return
        last_t = df["time"].iloc[-1]
        if last_t == self.last_candle_time:
            return                      # nayi candle abhi bani nahi
        self.last_candle_time = last_t
        side, reason = strategy.get_signal(df)
        self.last_signal = {"time": last_t.strftime("%H:%M"), "side": side, "reason": reason}
        print(f"{now_ist():%H:%M:%S} candle {last_t:%H:%M} -> {side or '-'} | {reason}")
        if side:
            self.propose_trade(side, reason)

    def remaining_loss_budget(self):
        """Aaj aur kitna loss le sakte hain. Profit se budget nahi badhta,
        pehle liye gaye loss se kam ho jaata hai."""
        return config.MAX_DAILY_LOSS_RS + min(self.day_pnl, 0.0)

    def propose_trade(self, side, reason):
        spot = self.api.nifty_spot()
        strike = strategy.pick_strike(spot, side)
        expiry = self.api.pick_expiry()
        c = self.api.option_contract(strike, side, expiry)
        lot = self.api.lot_size(c["symbol"])
        qty = lot * config.LOTS
        prem = c["ltp"]

        if prem <= 0 or prem > config.MAX_PREMIUM_RS:
            tg.send(f"ℹ️ {side} signal tha par premium ₹{prem} limit se bahar — skip")
            return
        sl, tgt = tick(prem * (1 - config.SL_PCT)), tick(prem * (1 + config.TARGET_PCT))
        risk, reward = (prem - sl) * qty, (tgt - prem) * qty

        # Risk guard: is ek trade ka max possible loss (SL hit) aaj ke bache hue
        # loss-budget se zyada na ho. Warna ek hi SL daily max loss paar kar sakta hai.
        budget = self.remaining_loss_budget()
        if risk > budget:
            tg.send(f"ℹ️ {side} signal tha par is trade ka risk ₹{risk:,.0f} > aaj ka bacha "
                    f"loss-budget ₹{budget:,.0f} — skip.\n"
                    f"(Daily max loss ₹{config.MAX_DAILY_LOSS_RS}. Sasta contract ya chhota lot chahiye.)")
            return

        emoji = "🟢" if side == "CALL" else "🔴"
        msg = (f"{emoji} {side} SIGNAL — Nifty {spot:.1f}\n{reason}\n\n"
               f"Contract: {c['symbol']}\nExpiry: {expiry}\n"
               f"Premium: ₹{prem}  | Qty: {qty} ({config.LOTS} lot)\n"
               f"Capital: ₹{prem*qty:,.0f}\n"
               f"SL: ₹{sl} (risk ₹{risk:,.0f})\nTarget: ₹{tgt} (reward ₹{reward:,.0f})"
               + (f"\nIV {c['iv']:.1f}% | Delta {c['delta']:.2f}" if c.get("iv") and c.get("delta") else ""))

        if not tg.ask_confirm(msg):
            tg.send("❌ Skip kiya.")
            return

        now_prem = self.api.option_ltp(c["symbol"])
        if abs(now_prem - prem) / prem > config.MAX_PRICE_DRIFT_PCT:
            tg.send(f"⚠️ Premium ₹{prem} se ₹{now_prem} ho gaya (bahut hila) — trade skip.")
            return
        self.enter(c["symbol"], qty, now_prem, side)

    def enter(self, symbol, qty, ltp, side):
        limit = tick(ltp * (1 + config.ENTRY_LIMIT_BUFFER_PCT))
        oid = self.api.buy_limit(symbol, qty, limit)
        ok, avg = self.api.wait_fill(oid, config.ENTRY_FILL_WAIT_SEC)
        if not ok:
            self.api.cancel(oid)
            tg.send(f"⚠️ Entry order fill nahi hua, cancel kar diya ({symbol}).")
            return
        entry = avg or ltp
        sl = tick(entry * (1 - config.SL_PCT))
        sl_oid = self.api.sell_stoploss(symbol, qty, sl)
        self.pos = {"symbol": symbol, "qty": qty, "entry": entry, "sl": sl,
                    "target": tick(entry * (1 + config.TARGET_PCT)), "sl_oid": sl_oid,
                    "side": side, "trailed": False}
        self.trades += 1
        tg.send(f"✅ ENTRY: {symbol} x{qty} @ ₹{entry}\nSL ₹{sl} (exchange par laga) | "
                f"Target ₹{self.pos['target']}")

    # ---------------- exit ----------------
    def manage(self):
        p = self.pos
        ltp = self.api.option_ltp(p["symbol"])
        self.last_ltp = ltp

        # Live: exchange wala SL hit hua?
        if not config.PAPER_MODE:
            status, avg = self.api.order_state(p["sl_oid"])
            if status in {"EXECUTED", "COMPLETED", "COMPLETE", "FILLED"}:
                return self.close(avg or p["sl"], "🛑 STOP LOSS hit", already_sold=True)
        elif ltp <= p["sl"]:
            return self.close(p["sl"], "🛑 STOP LOSS hit", already_sold=True)

        if ltp >= p["target"]:
            return self.close(ltp, "🎯 TARGET hit")
        if minutes_now() >= hhmm(config.SQUARE_OFF):
            return self.close(ltp, "⏰ 3:15 square-off")

        # Trailing: 25% profit par SL ko cost par
        if not p["trailed"] and ltp >= p["entry"] * (1 + config.TRAIL_AFTER_PCT):
            p["sl"] = tick(p["entry"])
            self.api.modify_stoploss(p["sl_oid"], p["symbol"], p["qty"], p["sl"])
            p["trailed"] = True
            tg.send(f"🔒 SL cost par shift: ₹{p['sl']} (ab ye trade loss me nahi jayega*)\n"
                    f"*gap/slippage ko chhod kar")

    def close(self, price, why, already_sold=False):
        p = self.pos
        if not already_sold:
            self.api.cancel(p["sl_oid"])
            oid = self.api.sell_limit(p["symbol"], p["qty"], tick(price * 0.99))
            ok, avg = self.api.wait_fill(oid, 20)
            if not ok:
                # thoda aur neeche try karo
                self.api.cancel(oid)
                ltp = self.api.option_ltp(p["symbol"])
                oid = self.api.sell_limit(p["symbol"], p["qty"], tick(ltp * 0.97))
                ok, avg = self.api.wait_fill(oid, 20)
                if not ok:
                    tg.send(f"🚨 EXIT FILL NAHI HUA — {p['symbol']} Groww app se turant khud band karein!")
                    return
            price = avg or price
        pnl = (price - p["entry"]) * p["qty"]
        self.day_pnl += pnl
        self._log_trade(p, price, why, pnl)
        self.pos = None
        self.last_ltp = None
        tg.send(f"{why}\n{p['symbol']} exit @ ₹{price:.2f}\nTrade P&L: ₹{pnl:,.0f} | "
                f"Aaj ka P&L: ₹{self.day_pnl:,.0f} (charges alag)")
        if self.day_pnl <= -config.MAX_DAILY_LOSS_RS:
            tg.send("⛔ Daily max loss limit — aaj ke liye naye trade band.")

    # ---------------- loop ----------------
    def _request_stop(self, *_):
        self._stop = True

    def run(self):
        # SIGTERM (systemctl stop / dashboard) ya Ctrl+C par graceful stop: position square-off
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                signal.signal(sig, self._request_stop)
            except Exception:
                pass
        while True:
            try:
                if self._stop:
                    tg.send("🛑 Manual STOP mila — band kar rahe hain.")
                    if self.pos:
                        self.close(self.api.option_ltp(self.pos["symbol"]), "🛑 Manual STOP — square-off")
                    break
                t = minutes_now()
                if t >= hhmm("15:30"):
                    break
                if self.pos:
                    self.manage()
                elif self.can_enter():
                    self.check_signal()
            except Exception as e:
                traceback.print_exc()
                tg.send(f"⚠️ Bot error: {e}")
                time.sleep(10)
            self._save_state()
            time.sleep(config.POLL_SEC)
        self._save_state(running=False)
        tg.send(f"📊 Din khatam. Trades: {self.trades} | P&L: ₹{self.day_pnl:,.0f} (charges alag)")


if __name__ == "__main__":
    closed, why = market_closed_today()
    if closed:
        print(f"{now_ist():%Y-%m-%d} market band ({why}) — bot aaj nahi chala.")
        raise SystemExit(0)
    config.require_secrets()   # .env me keys bhari hain ya nahi, pehle check
    Bot().run()
