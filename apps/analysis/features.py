"""
Feature construction for one pair/timeframe, with higher-timeframe context.

NO-LOOK-AHEAD RULE FOR MULTI-TIMEFRAME DATA
A bar is indexed by its OPEN time. A 4h bar opening at 08:00 is only complete at
12:00. A 15m base bar opening at 10:00 closes at 10:15; at that moment the latest
*complete* 4h bar is the 04:00-08:00 one. The 08:00-12:00 bar is still forming and
must not be used. We therefore merge on bar CLOSE times with a backward as-of
join, so each base bar only sees higher-timeframe bars that had already closed.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import (MTF_WEIGHTS, TIMEFRAME_MINUTES, SignalConfig, context_timeframes)
from .indicators import add_indicators
from .patterns import detect_patterns
from .sessions import rollover_mask, session_labels, session_quality, market_open_mask
from .structure import compute_structure

OHLC = ["open", "high", "low", "close"]


def clean_candles(df: pd.DataFrame) -> pd.DataFrame:
    """Sort, de-duplicate, drop impossible bars. Never fabricates or fills prices."""
    out = df.copy()
    out.index = pd.DatetimeIndex(out.index)
    if out.index.tz is None:
        out.index = out.index.tz_localize("UTC")
    out.index = out.index.tz_convert("UTC").astype("datetime64[ns, UTC]")
    out.index.name = "time"
    out = out[~out.index.duplicated(keep="last")].sort_index()
    for col in OHLC:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    if "volume" not in out:
        out["volume"] = 0.0
    bad = (
        out[OHLC].isna().any(axis=1)
        | (out[OHLC] <= 0).any(axis=1)
        | (out["high"] < out["low"])
        | (out["high"] < out[["open", "close"]].max(axis=1))
        | (out["low"] > out[["open", "close"]].min(axis=1))
    )
    return out.loc[~bad, OHLC + ["volume"]]


def resample_ohlc(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Aggregate a finer series to ``timeframe``, keeping only COMPLETE buckets.

    A bucket is complete when its end time is not after the close of the last source bar
    (so the still-forming bucket is never returned) and it holds at least half the source
    bars expected (so weekend stubs and data holes are dropped).
    """
    minutes = TIMEFRAME_MINUTES[timeframe]
    rule = f"{minutes}min"
    src_minutes = max(1, int(round(pd.Series(df.index).diff().dt.total_seconds().median() / 60)))
    agg = df.resample(rule, label="left", closed="left", origin="epoch").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    )
    count = df["close"].resample(rule, label="left", closed="left", origin="epoch").count()
    last_close = df.index[-1] + pd.Timedelta(minutes=src_minutes)
    complete = (agg.index + pd.Timedelta(minutes=minutes)) <= last_close
    enough = count.to_numpy() >= 0.5 * max(1, minutes // src_minutes)
    agg = agg[complete & enough].dropna(subset=["open"])
    agg.index = agg.index.astype("datetime64[ns, UTC]")
    agg.index.name = "time"
    return agg


def tf_direction(df: pd.DataFrame, structure: pd.DataFrame) -> pd.Series:
    """Directional read of one timeframe in [-1, 1] (EMA stack, EMA200, MACD, structure)."""
    c = df["close"]
    stack = np.where((df.ema20 > df.ema50) & (df.ema50 > df.ema200), 1.0,
                     np.where((df.ema20 < df.ema50) & (df.ema50 < df.ema200), -1.0, 0.0))
    side = np.sign(c - df.ema200).fillna(0.0).to_numpy()
    macd_dir = np.sign(df.macd_hist).fillna(0.0).to_numpy()
    struct = structure["trend"].to_numpy(float)
    score = 0.35 * stack + 0.20 * side + 0.15 * macd_dir + 0.30 * struct
    score = pd.Series(score, index=df.index)
    return score.where(df.ema200.notna())


def _close_time(index: pd.DatetimeIndex, timeframe: str) -> pd.DatetimeIndex:
    return index + pd.Timedelta(minutes=TIMEFRAME_MINUTES[timeframe])


def htf_context(base_index: pd.DatetimeIndex, base_tf: str,
                htf: dict[str, pd.DataFrame], cfg: SignalConfig) -> pd.DataFrame:
    """Weighted higher-timeframe direction, aligned without look-ahead."""
    base_close = pd.DataFrame({"t": _close_time(base_index, base_tf)}, index=base_index)
    base_close["t"] = base_close["t"].astype("datetime64[ns, UTC]")
    result = pd.DataFrame(index=base_index)
    num = np.zeros(len(base_index))
    den = np.zeros(len(base_index))
    for tf in context_timeframes(base_tf):
        frame = htf.get(tf)
        if frame is None or len(frame) < 60:
            result[f"htf_{tf}"] = np.nan
            continue
        frame = clean_candles(frame)
        ind = add_indicators(frame)
        st = compute_structure(ind, k=cfg.swing_k, memory=cfg.structure_memory)
        d = tf_direction(ind, st)
        right = pd.DataFrame({"t": _close_time(d.index, tf).astype("datetime64[ns, UTC]"),
                              "dir": d.to_numpy()}).dropna().sort_values("t")
        merged = pd.merge_asof(base_close.reset_index(drop=True).sort_values("t"),
                               right, on="t", direction="backward")
        vals = merged["dir"].to_numpy(float)
        result[f"htf_{tf}"] = vals
        w = MTF_WEIGHTS[tf]
        ok = ~np.isnan(vals)
        num[ok] += w * vals[ok]
        den[ok] += w
    result["htf_net"] = np.where(den > 0, num / np.where(den > 0, den, 1), np.nan)
    result["htf_coverage"] = den
    return result


def build_features(df: pd.DataFrame, pair: str, timeframe: str,
                   htf: dict[str, pd.DataFrame] | None = None,
                   cfg: SignalConfig | None = None) -> pd.DataFrame:
    cfg = cfg or SignalConfig()
    base = clean_candles(df)
    f = add_indicators(base)
    f = f.join(detect_patterns(f))
    f = f.join(compute_structure(f, k=cfg.swing_k, memory=cfg.structure_memory))
    f = f.join(htf_context(f.index, timeframe, htf or {}, cfg))
    f["atr_median100"] = f["atr"].rolling(100, min_periods=50).median()
    f["atr_ratio"] = f["atr"] / f["atr_median100"]
    f["session"] = session_labels(f.index, pair)
    f["session_quality"] = session_quality(f["session"].to_numpy())
    f["market_open"] = market_open_mask(f.index, pair)
    f["rollover"] = rollover_mask(f.index, pair)
    rng = (f["high"] - f["low"]).replace(0, np.nan)
    f["body_ratio"] = (f["close"] - f["open"]).abs() / rng
    f["upper_wick"] = (f["high"] - f[["open", "close"]].max(axis=1)) / rng
    f["lower_wick"] = (f[["open", "close"]].min(axis=1) - f["low"]) / rng
    f["bb_pos"] = (f["close"] - f["bb_lower"]) / (f["bb_upper"] - f["bb_lower"]).replace(0, np.nan)
    f["bb_width"] = (f["bb_upper"] - f["bb_lower"]) / f["bb_middle"]
    f.attrs.update(pair=pair, timeframe=timeframe)
    return f
