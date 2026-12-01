"""
Backtest (estimate) — how the strategy would have done on the last ~3 months of Nifty 5-min data.

Historical option premium data isn't available, so it's an approximation:
  change in option premium ≈ delta (0.5) × Nifty's move
  Theta (time decay), IV changes, slippage and charges are NOT included -> real results would be worse.

Run:
  python backtest.py                 # fetches data from Groww (needs API login)
  python backtest.py nifty_5min.csv  # your own CSV (columns: time,open,high,low,close)
"""
import sys
from datetime import timedelta

import pandas as pd

import config
import strategy

# Avoid a crash when printing characters like ₹ on a Windows console (cp1252)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ASSUMED_PREMIUM = 150     # assumed ATM weekly premium (₹)
DELTA = 0.5
QTY = config.FALLBACK_LOT_SIZE * config.LOTS
COST_PER_TRADE = 60       # rough estimate of brokerage + taxes (₹)


def fetch_from_groww(days=85):
    config.require_secrets()   # keys are needed for Groww login (not needed if you pass a CSV)
    from groww_client import Groww, now_ist, candles_to_df, candle_interval_token
    api = Groww()
    end, frames = now_ist(), []
    while days > 0:
        chunk = min(14, days)
        start = end - timedelta(days=chunk)
        r = api.g.get_historical_candles(
            groww_symbol="NSE-NIFTY", exchange=api.g.EXCHANGE_NSE, segment=api.g.SEGMENT_CASH,
            start_time=start.strftime("%Y-%m-%d %H:%M:%S"), end_time=end.strftime("%Y-%m-%d %H:%M:%S"),
            candle_interval=candle_interval_token(config.CANDLE_MINUTES))
        if r.get("candles"):
            frames.append(candles_to_df(r["candles"]))
        end, days = start, days - chunk
    df = pd.concat(frames).drop_duplicates("time").sort_values("time").reset_index(drop=True)
    df.to_csv("nifty_5min.csv", index=False)
    return df


def run(df: pd.DataFrame):
    df = df.copy()
    df["time"] = pd.to_datetime(df["time"])
    df["mins"] = df["time"].dt.hour * 60 + df["time"].dt.minute
    df["date"] = df["time"].dt.date
    h = lambda s: int(s[:2]) * 60 + int(s[3:])
    sl_pts = ASSUMED_PREMIUM * config.SL_PCT / DELTA
    tgt_pts = ASSUMED_PREMIUM * config.TARGET_PCT / DELTA
    trail_pts = ASSUMED_PREMIUM * config.TRAIL_AFTER_PCT / DELTA

    trades, i = [], config.EMA_SLOW + 5
    day_count, day_pnl, cur_day = 0, 0.0, None
    while i < len(df) - 1:
        row = df.iloc[i]
        if row.date != cur_day:
            cur_day, day_count, day_pnl = row.date, 0, 0.0
        ok_time = h(config.ENTRY_START) <= row.mins + config.CANDLE_MINUTES <= h(config.ENTRY_END)
        if not ok_time or day_count >= config.MAX_TRADES_PER_DAY or day_pnl <= -config.MAX_DAILY_LOSS_RS:
            i += 1
            continue
        side, _ = strategy.get_signal(df.iloc[max(0, i - 200): i + 1][["time", "open", "high", "low", "close"]])
        if not side:
            i += 1
            continue
        # entry at the next candle's open
        j, d = i + 1, (1 if side == "CALL" else -1)
        entry = df.iloc[j].open
        stop, target, result = entry - d * sl_pts, entry + d * tgt_pts, None
        while j < len(df) and df.iloc[j].date == row.date:
            c = df.iloc[j]
            lo, hi = (c.low, c.high) if d == 1 else (-c.high, -c.low)
            s, t, e = d * stop, d * target, d * entry
            if lo <= s:
                result = (stop, "SL"); break
            if hi >= t:
                result = (target, "TARGET"); break
            if hi >= e + trail_pts and d * stop < e:
                stop = entry                          # SL to cost
            if c.mins >= h(config.SQUARE_OFF):
                result = (c.close, "SQUAREOFF"); break
            j += 1
        if result is None:
            result = (df.iloc[j - 1].close, "EOD")
        exit_px, why = result
        pnl = (exit_px - entry) * d * DELTA * QTY - COST_PER_TRADE
        trades.append({"date": row.date, "time": df.iloc[i + 1].time.strftime("%H:%M"), "side": side,
                       "nifty_entry": round(entry, 1), "nifty_exit": round(exit_px, 1),
                       "exit": why, "pnl_rs": round(pnl)})
        day_count += 1
        day_pnl += pnl
        i = j + 1
    return pd.DataFrame(trades)


def report(t: pd.DataFrame):
    if t.empty:
        print("No trades generated.")
        return
    wins = t[t.pnl_rs > 0]
    eq = t.pnl_rs.cumsum()
    print(t.to_string(index=False))
    print("\n========= SUMMARY (estimate) =========")
    print(f"Trades: {len(t)} | Win rate: {len(wins)/len(t)*100:.1f}%")
    print(f"Total P&L: ₹{t.pnl_rs.sum():,.0f} | Avg/trade: ₹{t.pnl_rs.mean():,.0f}")
    print(f"Max drawdown: ₹{(eq.cummax() - eq).max():,.0f}")
    print(t.exit.value_counts().to_string())
    print("Remember: theta decay and slippage not included — real P&L will be lower.")


if __name__ == "__main__":
    data = pd.read_csv(sys.argv[1]) if len(sys.argv) > 1 else fetch_from_groww()
    res = run(data)
    report(res)
    res.to_csv("backtest_trades.csv", index=False)
