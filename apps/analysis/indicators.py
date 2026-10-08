"""
Technical indicators. Every function is CAUSAL: the value at bar t uses only
bars <= t. (Verified by tests/test_no_lookahead.py.)

Input frames are indexed by bar-OPEN time (UTC) with open/high/low/close columns.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(series: pd.Series, n: int) -> pd.Series:
    return series.ewm(span=n, adjust=False, min_periods=n).mean()


def wilder_smooth(values: pd.Series, n: int) -> pd.Series:
    """Wilder's smoothing, seeded with the simple mean of the first ``n`` valid values."""
    arr = values.to_numpy(dtype=float)
    out = np.full(arr.shape, np.nan)
    valid = np.flatnonzero(~np.isnan(arr))
    if len(valid) < n:
        return pd.Series(out, index=values.index)
    start = valid[0] + n - 1
    out[start] = arr[valid[0]: start + 1].mean()
    for i in range(start + 1, len(arr)):
        x = arr[i]
        out[i] = out[i - 1] if np.isnan(x) else (out[i - 1] * (n - 1) + x) / n
    return pd.Series(out, index=values.index)


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    # first diff is NaN, so smoothing seeds on bars 1..n -> first RSI at index n
    avg_gain = wilder_smooth(gain, n)
    avg_loss = wilder_smooth(loss, n)
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out = 100.0 - 100.0 / (1.0 + rs)
    out = out.where(avg_loss != 0.0, 100.0)          # no losses -> RSI 100
    return out.where(avg_gain.notna() & avg_loss.notna())


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    line = ema(close, fast) - ema(close, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return line, sig, line - sig


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1, skipna=False)
    return tr


def atr(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14) -> pd.Series:
    return wilder_smooth(true_range(high, low, close), n)


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0):
    mid = close.rolling(n, min_periods=n).mean()
    sd = close.rolling(n, min_periods=n).std(ddof=0)
    return mid + k * sd, mid, mid - k * sd


def adx(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14) -> pd.Series:
    up = high.diff()
    down = -low.diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=high.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=high.index)
    plus_dm[up.isna()] = np.nan
    minus_dm[up.isna()] = np.nan
    atr_n = atr(high, low, close, n)
    plus_di = 100 * wilder_smooth(plus_dm, n) / atr_n
    minus_di = 100 * wilder_smooth(minus_dm, n) / atr_n
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    return wilder_smooth(dx, n)


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of ``df`` with the standard indicator columns appended."""
    out = df.copy()
    c, h, l = out["close"], out["high"], out["low"]
    out["ema20"], out["ema50"], out["ema200"] = ema(c, 20), ema(c, 50), ema(c, 200)
    out["rsi"] = rsi(c, 14)
    out["macd"], out["macd_signal"], out["macd_hist"] = macd(c)
    out["atr"] = atr(h, l, c, 14)
    out["bb_upper"], out["bb_middle"], out["bb_lower"] = bollinger(c)
    out["adx"] = adx(h, l, c, 14)
    return out
