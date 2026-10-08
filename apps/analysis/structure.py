"""
Market structure / Smart-Money-Concept features, built to be strictly causal.

Swing points need ``k`` bars on each side to be recognised. A swing at bar i is
therefore only *known* at bar i+k, and that is the earliest bar at which this
module will use it. The original BOS detector compared the current (possibly
still forming) bar to the previous one; that is not market structure and leaks
the future when replayed historically.

Outputs (all aligned to the input index):
  swing_high / swing_low   price of the most recent CONFIRMED swing
  trend                    +1 / -1 / 0 from the BOS / CHoCH state machine
  bos, choch               +1 / -1 on the bar the break happens (else 0)
  bars_since_break         bars since the last BOS or CHoCH
  sweep                    +1 bullish / -1 bearish liquidity sweep on this bar
  fvg_retest, ob_retest    +1 / -1 when price retests an unmitigated zone
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def confirmed_swings(high: pd.Series, low: pd.Series, k: int = 3) -> pd.DataFrame:
    window = 2 * k + 1
    is_sh = (high == high.rolling(window, center=True, min_periods=window).max())
    is_sl = (low == low.rolling(window, center=True, min_periods=window).min())
    # shift by k: the swing at i is first usable at i+k
    sh_price = high.where(is_sh).shift(k)
    sl_price = low.where(is_sl).shift(k)
    return pd.DataFrame(
        {"swing_high": sh_price.ffill(), "swing_low": sl_price.ffill(),
         "swing_high_new": sh_price.notna(), "swing_low_new": sl_price.notna()},
        index=high.index,
    )


def compute_structure(df: pd.DataFrame, k: int = 3, memory: int = 20,
                      atr_col: str = "atr", fvg_lookback: int = 100) -> pd.DataFrame:
    n = len(df)
    o = df["open"].to_numpy(float)
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    a = df[atr_col].to_numpy(float)

    sw = confirmed_swings(df["high"], df["low"], k)
    sh = sw["swing_high"].to_numpy(float)
    sl = sw["swing_low"].to_numpy(float)

    trend = np.zeros(n, dtype=int)
    bos = np.zeros(n, dtype=int)
    choch = np.zeros(n, dtype=int)
    since = np.full(n, 9999, dtype=int)
    sweep = np.zeros(n, dtype=int)
    fvg_retest = np.zeros(n, dtype=int)
    ob_retest = np.zeros(n, dtype=int)

    cur_trend = 0
    consumed_high = np.nan
    consumed_low = np.nan
    last_break = -10_000
    prev_sh = prev_sl = np.nan      # the swing before the current confirmed one
    seen_sh = seen_sl = np.nan

    # zones: [direction, bottom, top, created_index]
    fvg_zones: list[list] = []
    ob_zones: list[list] = []

    for t in range(n):
        lvl_h, lvl_l = sh[t], sl[t]
        if lvl_h != seen_sh and not np.isnan(lvl_h):      # a new swing high was just confirmed
            prev_sh, seen_sh = seen_sh, lvl_h
        if lvl_l != seen_sl and not np.isnan(lvl_l):
            prev_sl, seen_sl = seen_sl, lvl_l
        if cur_trend == 0:
            # infer trend from the swing sequence: HH/HL -> up, LH/LL -> down
            dh = np.sign(lvl_h - prev_sh) if not (np.isnan(lvl_h) or np.isnan(prev_sh)) else 0
            dl = np.sign(lvl_l - prev_sl) if not (np.isnan(lvl_l) or np.isnan(prev_sl)) else 0
            if dh + dl >= 1 and dh >= 0 and dl >= 0:
                cur_trend = 1
            elif dh + dl <= -1 and dh <= 0 and dl <= 0:
                cur_trend = -1
        broke = 0
        if not np.isnan(lvl_h) and c[t] > lvl_h and lvl_h != consumed_high:
            consumed_high = lvl_h
            if cur_trend == -1:
                choch[t] = 1
            else:
                bos[t] = 1
            cur_trend, broke = 1, 1
        elif not np.isnan(lvl_l) and c[t] < lvl_l and lvl_l != consumed_low:
            consumed_low = lvl_l
            if cur_trend == 1:
                choch[t] = -1
            else:
                bos[t] = -1
            cur_trend, broke = -1, -1
        if broke:
            last_break = t
            # order block: last opposite-colour candle in the 10 bars before the break
            for j in range(t - 1, max(t - 11, -1), -1):
                if broke == 1 and c[j] < o[j]:
                    ob_zones.append([1, l[j], h[j], t])
                    break
                if broke == -1 and c[j] > o[j]:
                    ob_zones.append([-1, l[j], h[j], t])
                    break
        trend[t] = cur_trend
        since[t] = t - last_break if last_break > -10_000 else 9999

        # liquidity sweep: wick through the last confirmed swing, close back inside
        if not np.isnan(lvl_h) and h[t] > lvl_h and c[t] < lvl_h:
            sweep[t] = -1
        elif not np.isnan(lvl_l) and l[t] < lvl_l and c[t] > lvl_l:
            sweep[t] = 1

        # --- retests of zones that already existed BEFORE this bar ---
        for zones, store in ((fvg_zones, fvg_retest), (ob_zones, ob_retest)):
            alive = []
            for z in zones:
                d, bot, top, born = z
                if t - born > fvg_lookback:
                    continue
                if t > born:
                    if d == 1:
                        if c[t] < bot:           # mitigated: closed through the zone
                            continue
                        if l[t] <= top and c[t] >= bot and store[t] == 0:
                            store[t] = 1
                    else:
                        if c[t] > top:
                            continue
                        if h[t] >= bot and c[t] <= top and store[t] == 0:
                            store[t] = -1
                alive.append(z)
            zones[:] = alive[-8:]

        # --- new fair value gaps completed on this bar (usable from t+1) ---
        if t >= 2 and not np.isnan(a[t]):
            min_gap = 0.1 * a[t]
            if l[t] - h[t - 2] > min_gap:
                fvg_zones.append([1, h[t - 2], l[t], t])
            elif l[t - 2] - h[t] > min_gap:
                fvg_zones.append([-1, h[t], l[t - 2], t])

    return pd.DataFrame(
        {
            "swing_high": sh, "swing_low": sl, "trend": trend, "bos": bos, "choch": choch,
            "bars_since_break": since, "sweep": sweep,
            "fvg_retest": fvg_retest, "ob_retest": ob_retest,
        },
        index=df.index,
    )
