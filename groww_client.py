"""Groww API wrapper. In PAPER_MODE orders are simulated; market data is real."""
import time
from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo

import pandas as pd
from growwapi import GrowwAPI
from growwapi.groww.exceptions import GrowwAPIAuthenticationException

import config

IST = ZoneInfo("Asia/Kolkata")
FILLED = {"EXECUTED", "COMPLETED", "COMPLETE", "FILLED"}
DEAD = {"REJECTED", "CANCELLED", "CANCELED", "FAILED"}

# config.CANDLE_MINUTES -> Groww SDK candle_interval constant (new get_historical_candles API)
CANDLE_INTERVAL_BY_MIN = {
    1: GrowwAPI.CANDLE_INTERVAL_MIN_1, 2: GrowwAPI.CANDLE_INTERVAL_MIN_2,
    3: GrowwAPI.CANDLE_INTERVAL_MIN_3, 5: GrowwAPI.CANDLE_INTERVAL_MIN_5,
    10: GrowwAPI.CANDLE_INTERVAL_MIN_10, 15: GrowwAPI.CANDLE_INTERVAL_MIN_15,
    30: GrowwAPI.CANDLE_INTERVAL_MIN_30, 60: GrowwAPI.CANDLE_INTERVAL_HOUR_1,
}


def candle_interval_token(minutes):
    return CANDLE_INTERVAL_BY_MIN.get(minutes, GrowwAPI.CANDLE_INTERVAL_MIN_5)


def now_ist() -> datetime:
    return datetime.now(IST)


def tick(price: float) -> float:
    """Round the option price to the 0.05 tick."""
    return round(round(price / 0.05) * 0.05, 2)


class _AuthRetryProxy:
    """Transparent wrapper around the GrowwAPI client.

    Groww access tokens expire mid-session, so any call can fail with
    GrowwAPIAuthenticationException even though the credentials are still
    valid. When that happens we fetch a fresh token once and retry the call,
    so the bot self-heals instead of looping on "Authentication failed".
    Non-callable attributes (EXCHANGE_NSE, SEGMENT_CASH, …) pass straight
    through to the live client.
    """

    def __init__(self, owner: "Groww"):
        self._owner = owner

    def __getattr__(self, name):
        attr = getattr(self._owner._api, name)
        if not callable(attr):
            return attr

        def wrapped(*args, **kwargs):
            try:
                return attr(*args, **kwargs)
            except GrowwAPIAuthenticationException:
                print("[auth] Groww token expired/invalid — re-authenticating…")
                self._owner._authenticate()   # raises if credentials are truly bad
                # rebind to the method on the freshly authenticated client and retry once
                return getattr(self._owner._api, name)(*args, **kwargs)

        return wrapped


class Groww:
    def __init__(self):
        self._api = None
        self._authenticate()
        self.g = _AuthRetryProxy(self)
        self._instruments = None
        self._paper_id = 0

    def _authenticate(self):
        """(Re)acquire a Groww access token and build a fresh API client."""
        if config.GROWW_API_SECRET:
            token = GrowwAPI.get_access_token(api_key=config.GROWW_API_KEY,
                                              secret=config.GROWW_API_SECRET)
        else:
            import pyotp
            totp = pyotp.TOTP(config.GROWW_TOTP_SECRET).now()
            token = GrowwAPI.get_access_token(api_key=config.GROWW_API_KEY, totp=totp)
        self._api = GrowwAPI(token)

    # ---------- market data ----------
    def nifty_candles_today(self) -> pd.DataFrame:
        """Only today's CLOSED 5-min candles (plus prior days, so the EMA warms up)."""
        end = now_ist()
        start = end - timedelta(days=4)
        resp = self.g.get_historical_candles(
            groww_symbol="NSE-NIFTY", exchange=self.g.EXCHANGE_NSE, segment=self.g.SEGMENT_CASH,
            start_time=start.strftime("%Y-%m-%d %H:%M:%S"),
            end_time=end.strftime("%Y-%m-%d %H:%M:%S"),
            candle_interval=candle_interval_token(config.CANDLE_MINUTES))
        return candles_to_df(resp.get("candles", []), drop_open_candle=True)

    def nifty_spot(self) -> float:
        r = self.g.get_ltp(segment=self.g.SEGMENT_CASH, exchange_trading_symbols="NSE_NIFTY")
        return float(r["NSE_NIFTY"])

    def option_ltp(self, symbol: str) -> float:
        key = f"NSE_{symbol}"
        r = self.g.get_ltp(segment=self.g.SEGMENT_FNO, exchange_trading_symbols=key)
        return float(r[key])

    def instruments(self) -> pd.DataFrame:
        if self._instruments is None:
            self._instruments = self.g.get_all_instruments()
        return self._instruments

    def nifty_options(self) -> pd.DataFrame:
        df = self.instruments()
        und = df.get("underlying_symbol", df.get("name"))
        m = (und.astype(str).str.upper() == "NIFTY") & df["instrument_type"].isin(["CE", "PE"])
        if "exchange" in df:
            m &= df["exchange"].astype(str).str.upper() == "NSE"
        return df[m].copy()

    def pick_expiry(self) -> str:
        """Nearest expiry (YYYY-MM-DD). On expiry day, the next one if config says so."""
        today = now_ist().date()
        try:
            exp = sorted({pd.to_datetime(x).date() for x in self.nifty_options()["expiry_date"].dropna()})
        except Exception as e:
            print(f"[warn] couldn't get expiry from the instrument list ({e}); assuming next Tuesday")
            exp = [today + timedelta(days=(1 - today.weekday()) % 7 + 7 * k) for k in range(2)]
        exp = [d for d in exp if d >= today]
        if config.SKIP_EXPIRY_DAY_CONTRACT and exp and exp[0] == today and len(exp) > 1:
            return exp[1].isoformat()
        return exp[0].isoformat()

    def is_expiry_day(self) -> bool:
        today = now_ist().date()
        try:
            return any(pd.to_datetime(x).date() == today
                       for x in self.nifty_options()["expiry_date"].dropna().unique())
        except Exception:
            return today.weekday() == 1

    def lot_size(self, symbol: str) -> int:
        try:
            df = self.nifty_options()
            row = df[df["trading_symbol"] == symbol]
            return int(row["lot_size"].iloc[0])
        except Exception:
            return config.FALLBACK_LOT_SIZE

    def option_contract(self, strike: int, side: str, expiry: str) -> dict:
        chain = self.g.get_option_chain(exchange=self.g.EXCHANGE_NSE, underlying="NIFTY",
                                        expiry_date=expiry)
        strikes = chain["strikes"]
        node = strikes.get(str(strike)) or strikes.get(strike) or strikes.get(f"{strike}.0") \
            or strikes.get(float(strike))
        if not node:
            raise ValueError(f"Strike {strike} not found in the option chain")
        leg = node["CE" if side == "CALL" else "PE"]
        return {"symbol": leg["trading_symbol"], "ltp": float(leg["ltp"]),
                "oi": leg.get("open_interest"), "iv": (leg.get("greeks") or {}).get("iv"),
                "delta": (leg.get("greeks") or {}).get("delta")}

    # ---------- orders ----------
    def _place(self, symbol, qty, txn, order_type, price=None, trigger=None):
        if config.PAPER_MODE:
            self._paper_id += 1
            oid = f"PAPER-{self._paper_id}"
            print(f"[PAPER] {txn} {qty} {symbol} {order_type} price={price} trigger={trigger} -> {oid}")
            return oid
        kw = dict(trading_symbol=symbol, quantity=qty, validity=self.g.VALIDITY_DAY,
                  exchange=self.g.EXCHANGE_NSE, segment=self.g.SEGMENT_FNO,
                  product=self.g.PRODUCT_MIS, order_type=order_type,
                  transaction_type=txn)
        if price is not None:
            kw["price"] = tick(price)
        if trigger is not None:
            kw["trigger_price"] = tick(trigger)
        r = self.g.place_order(**kw)
        print(f"[ORDER] {r}")
        return r["groww_order_id"]

    def buy_limit(self, symbol, qty, price):
        return self._place(symbol, qty, self.g.TRANSACTION_TYPE_BUY, self.g.ORDER_TYPE_LIMIT, price=price)

    def sell_limit(self, symbol, qty, price):
        return self._place(symbol, qty, self.g.TRANSACTION_TYPE_SELL, self.g.ORDER_TYPE_LIMIT, price=price)

    def sell_stoploss(self, symbol, qty, trigger):
        """SL-limit order on the exchange (protection stays even if the bot stops).
        SL-M isn't allowed for options, so we keep the limit a bit lower."""
        return self._place(symbol, qty, self.g.TRANSACTION_TYPE_SELL, self.g.ORDER_TYPE_STOP_LOSS,
                           price=max(0.05, trigger * 0.90), trigger=trigger)

    def modify_stoploss(self, order_id, symbol, qty, trigger):
        if config.PAPER_MODE:
            print(f"[PAPER] SL modify {order_id} -> trigger {trigger}")
            return
        self.g.modify_order(groww_order_id=order_id, segment=self.g.SEGMENT_FNO,
                            order_type=self.g.ORDER_TYPE_STOP_LOSS, quantity=qty,
                            price=tick(max(0.05, trigger * 0.90)), trigger_price=tick(trigger))

    def cancel(self, order_id):
        if config.PAPER_MODE or not order_id:
            return
        try:
            self.g.cancel_order(groww_order_id=order_id, segment=self.g.SEGMENT_FNO)
        except Exception as e:
            print(f"[warn] cancel failed {order_id}: {e}")

    def order_state(self, order_id):
        """Return (status, avg_price)."""
        if config.PAPER_MODE:
            return "EXECUTED", None
        r = self.g.get_order_status(groww_order_id=order_id, segment=self.g.SEGMENT_FNO)
        status = str(r.get("order_status", "")).upper()
        avg = r.get("average_fill_price") or r.get("avg_fill_price") or r.get("price")
        return status, (float(avg) if avg else None)

    def wait_fill(self, order_id, wait_sec):
        end = time.time() + wait_sec
        while time.time() < end:
            status, avg = self.order_state(order_id)
            if status in FILLED:
                return True, avg
            if status in DEAD:
                return False, None
            time.sleep(2)
        return False, None


def candles_to_df(candles, drop_open_candle=False) -> pd.DataFrame:
    cols = ["time", "open", "high", "low", "close"]
    if not candles:
        return pd.DataFrame(columns=cols)
    # First 5 fields of each row: ts, open, high, low, close (the new API returns 7 fields per row)
    df = pd.DataFrame([row[:5] for row in candles], columns=["ts", "open", "high", "low", "close"])

    if pd.api.types.is_numeric_dtype(df["ts"]):
        # old format: epoch seconds (UTC) -> IST
        df["time"] = pd.to_datetime(df["ts"], unit="s", utc=True).dt.tz_convert(IST)
    else:
        # new format: ISO string, IST local time (no timezone)
        t = pd.to_datetime(df["ts"])
        df["time"] = t.dt.tz_localize(IST) if t.dt.tz is None else t.dt.tz_convert(IST)

    for c in ["open", "high", "low", "close"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values("time").reset_index(drop=True)
    if drop_open_candle:
        # drop the candle that is still forming
        cutoff = now_ist() - timedelta(minutes=config.CANDLE_MINUTES)
        df = df[df["time"] <= cutoff]
    return df[cols].reset_index(drop=True)
