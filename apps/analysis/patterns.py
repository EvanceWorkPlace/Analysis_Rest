"""
Vectorised candlestick pattern detection (causal: bar t uses bars <= t only).

``strength`` is an ordinal rating in [0, 1] built from candle geometry relative
to ATR. It is NOT a probability and is never presented as one. How well each
pattern actually performs is measured by the backtest/validation modules.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# Reliability prior for ordering patterns against one another (ordinal only).
BASE_WEIGHT = {
    "morning_star": 0.90, "evening_star": 0.90,
    "bullish_engulfing": 0.80, "bearish_engulfing": 0.80,
    "hammer": 0.60, "shooting_star": 0.60,
    "doji": 0.20,
}
DIRECTION = {
    "morning_star": 1, "bullish_engulfing": 1, "hammer": 1,
    "evening_star": -1, "bearish_engulfing": -1, "shooting_star": -1,
    "doji": 0,
}


def detect_patterns(df: pd.DataFrame, atr_col: str = "atr") -> pd.DataFrame:
    o, h, l, c = df["open"], df["high"], df["low"], df["close"]
    a = df[atr_col]
    body = (c - o).abs()
    rng = (h - l)
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - l
    bull, bear = c > o, c < o

    fell = c.shift(1) < c.shift(6)       # prior 5 bars drifted down
    rose = c.shift(1) > c.shift(6)

    sig_range = rng >= 0.5 * a           # ignore candles that are tiny versus ATR

    found = {}
    found["doji"] = (rng > 0) & (body <= 0.10 * rng) & sig_range

    small_body = body <= 0.35 * rng
    found["hammer"] = (
        small_body & (lower >= 2.0 * body) & (upper <= 0.30 * rng) & fell & sig_range & (rng > 0)
    )
    found["shooting_star"] = (
        small_body & (upper >= 2.0 * body) & (lower <= 0.30 * rng) & rose & sig_range & (rng > 0)
    )

    p_o, p_c = o.shift(1), c.shift(1)
    p_body = body.shift(1)
    found["bullish_engulfing"] = (
        (p_c < p_o) & bull & (o <= p_c) & (c >= p_o) & (body > p_body) & fell.shift(1, fill_value=False)
    )
    found["bearish_engulfing"] = (
        (p_c > p_o) & bear & (o >= p_c) & (c <= p_o) & (body > p_body) & rose.shift(1, fill_value=False)
    )

    b2_o, b2_c, b2_body = o.shift(2), c.shift(2), body.shift(2)
    b1_body = body.shift(1)
    big2 = b2_body >= 0.6 * a.shift(2)
    small1 = b1_body <= 0.35 * b2_body
    found["morning_star"] = (
        (b2_c < b2_o) & big2 & small1 & bull & (c > (b2_o + b2_c) / 2.0)
    )
    found["evening_star"] = (
        (b2_c > b2_o) & big2 & small1 & bear & (c < (b2_o + b2_c) / 2.0)
    )

    names = list(BASE_WEIGHT)
    n = len(df)
    best_name = np.array([""] * n, dtype=object)
    best_strength = np.zeros(n)
    best_dir = np.zeros(n, dtype=int)
    scale = np.clip((rng / a).to_numpy(dtype=float), 0.0, 1.0)
    scale = np.nan_to_num(scale)
    for name in names:
        mask = found[name].fillna(False).to_numpy(dtype=bool)
        strength = BASE_WEIGHT[name] * (0.5 + 0.5 * scale)
        better = mask & (strength > best_strength)
        best_name[better] = name
        best_strength[better] = strength[better]
        best_dir[better] = DIRECTION[name]

    out = pd.DataFrame(
        {"pattern": best_name, "pattern_dir": best_dir, "pattern_strength": best_strength},
        index=df.index,
    )
    for name in names:
        out[f"pat_{name}"] = found[name].fillna(False).to_numpy(dtype=bool)
    return out
