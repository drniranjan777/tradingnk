"""
Strategy: Nifty 5-minute EMA crossover + RSI filter (option BUYING only, limited risk).

CALL signal: 9 EMA crosses above 21 EMA, close above both EMAs, RSI > 55
PUT signal : 9 EMA crosses below 21 EMA, close below both EMAs, RSI < 45
Signals are checked only on fully formed (closed) candles.
"""
import pandas as pd

import config


def ema(series: pd.Series, n: int) -> pd.Series:
    return series.ewm(span=n, adjust=False).mean()


def rsi(series: pd.Series, n: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = gain / loss.replace(0, 1e-9)
    return 100 - 100 / (1 + rs)


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["ema_fast"] = ema(df["close"], config.EMA_FAST)
    df["ema_slow"] = ema(df["close"], config.EMA_SLOW)
    df["rsi"] = rsi(df["close"], config.RSI_PERIOD)
    return df


def get_signal(df: pd.DataFrame):
    """df = closed candles only (columns: time, open, high, low, close).
    Return: ("CALL"|"PUT"|None, reason_text)"""
    min_bars = config.EMA_SLOW + 5
    if len(df) < min_bars:
        return None, f"Too few candles ({len(df)}/{min_bars})"

    d = add_indicators(df)
    cur, prev = d.iloc[-1], d.iloc[-2]
    gap = cur.ema_fast - cur.ema_slow

    crossed_up = prev.ema_fast <= prev.ema_slow and cur.ema_fast > cur.ema_slow
    crossed_down = prev.ema_fast >= prev.ema_slow and cur.ema_fast < cur.ema_slow

    info = (f"Close {cur.close:.1f} | EMA{config.EMA_FAST} {cur.ema_fast:.1f} | "
            f"EMA{config.EMA_SLOW} {cur.ema_slow:.1f} | RSI {cur.rsi:.1f}")

    if (crossed_up and cur.close > cur.ema_fast and cur.close > cur.ema_slow
            and cur.rsi > config.RSI_CALL_MIN and gap >= config.MIN_EMA_GAP_POINTS):
        return "CALL", "Bullish crossover. " + info
    if (crossed_down and cur.close < cur.ema_fast and cur.close < cur.ema_slow
            and cur.rsi < config.RSI_PUT_MAX and -gap >= config.MIN_EMA_GAP_POINTS):
        return "PUT", "Bearish crossover. " + info
    return None, info


def pick_strike(spot: float, side: str) -> int:
    atm = int(round(spot / config.STRIKE_STEP) * config.STRIKE_STEP)
    shift = config.STRIKE_OFFSET * config.STRIKE_STEP
    # ITM: lower strike for CALL, higher strike for PUT
    return atm - shift if side == "CALL" else atm + shift
