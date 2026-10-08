"""
Event-driven backtester built to avoid the usual self-deception.

  * Signal on the CLOSE of bar i  ->  fill at the OPEN of bar i+1 (never at the close).
  * Spread is paid in full (half on entry, half on exit). Set it to your broker's real value.
  * If one bar touches both stop and target, the STOP is assumed to hit first.
  * Gaps through a stop fill at the (worse) open, gaps through a target are capped at the target.
  * One position per pair at a time (no overlapping trades inflating the count).
  * Trades still unresolved at the end of the data are marked OPEN and excluded from statistics.
  * Results are in R-multiples (1R = the planned stop distance) and converted to ZAR with a
    fixed risk amount per trade. There is no compounding and no leverage assumption.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import SignalConfig, assumed_spread_pips, pip_size

SNAPSHOT_COLUMNS = [
    "ema20", "ema50", "ema200", "rsi", "macd_hist", "atr", "adx", "bb_pos", "bb_width",
    "atr_ratio", "body_ratio", "upper_wick", "lower_wick", "session_quality",
    "s_trend", "s_momentum", "s_structure", "s_pattern", "s_smc", "s_mtf", "net", "htf_net",
]


@dataclass
class CostModel:
    spread_price: float
    risk_per_trade_zar: float = 1000.0
    account_zar: float = 100_000.0


def simulate_trade(o, h, l, c, e: int, direction: int, sl_dist: float, tp_dist: float,
                   spread: float, max_bars: int):
    """Simulate one trade entering at the open of bar ``e``. Returns a dict or None."""
    n = len(o)
    if e >= n or not np.isfinite(sl_dist) or not np.isfinite(tp_dist) or sl_dist <= 0:
        return None
    hs = spread / 2.0
    eff = o[e] + direction * hs
    sl_level = eff - direction * sl_dist
    tp_level = eff + direction * tp_dist
    sl_trig = sl_level + direction * hs
    tp_trig = tp_level + direction * hs
    end = min(e + max_bars, n)
    ow, hw, lw = o[e:end], h[e:end], l[e:end]
    if direction == 1:
        sl_hit, tp_hit = lw <= sl_trig, hw >= tp_trig
        gap = ow <= sl_trig
    else:
        sl_hit, tp_hit = hw >= sl_trig, lw <= tp_trig
        gap = ow >= sl_trig
    gap = gap.copy()
    gap[0] = False
    big = len(ow) + 1
    fs = int(np.argmax(sl_hit)) if sl_hit.any() else big
    ft = int(np.argmax(tp_hit)) if tp_hit.any() else big
    ambiguous = False
    if fs < big and fs <= ft:
        result, k = "SL", fs
        ambiguous = fs == ft
        exit_eff = (ow[k] - direction * hs) if gap[k] else sl_level
    elif ft < big:
        result, k = "TP", ft
        exit_eff = tp_level
    elif end - e < max_bars:
        return {"result": "OPEN", "entry_index": e}
    else:
        result, k = "TIMEOUT", len(ow) - 1
        exit_eff = c[e + k] - direction * hs
    r = direction * (exit_eff - eff) / sl_dist
    return {
        "result": result, "entry_index": e, "exit_index": e + k, "bars_held": k + 1,
        "entry_price": float(eff), "exit_price": float(exit_eff),
        "stop_loss": float(sl_level), "take_profit": float(tp_level),
        "r_multiple": float(r), "ambiguous": bool(ambiguous),
    }


def run_backtest(ev: pd.DataFrame, pair: str, cfg: SignalConfig | None = None,
                 costs: CostModel | None = None) -> dict:
    """Walk the evaluated frame bar by bar, taking every signal while flat."""
    cfg = cfg or SignalConfig()
    spread = (assumed_spread_pips(pair) * pip_size(pair)) if costs is None else costs.spread_price
    costs = costs or CostModel(spread_price=spread)
    o, h, l, c = (ev[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    direction = ev["direction"].to_numpy(int)
    sl_d, tp_d = ev["sl_dist"].to_numpy(float), ev["tp_dist"].to_numpy(float)
    idx = ev.index
    snap_cols = [c_ for c_ in SNAPSHOT_COLUMNS if c_ in ev.columns]
    snaps = ev[snap_cols].to_numpy(float)

    trades, free_from, n_open = [], 0, 0
    for i in np.flatnonzero(direction != 0):
        if i < free_from:
            continue
        sim = simulate_trade(o, h, l, c, i + 1, int(direction[i]), sl_d[i], tp_d[i],
                             costs.spread_price, cfg.max_hold_bars)
        if sim is None:
            continue
        if sim["result"] == "OPEN":
            n_open += 1
            continue
        free_from = sim["exit_index"] + 1
        trades.append({
            "signal_time": idx[i], "entry_time": idx[sim["entry_index"]],
            "exit_time": idx[sim["exit_index"]], "direction": "BUY" if direction[i] == 1 else "SELL",
            "entry_price": sim["entry_price"], "stop_loss": sim["stop_loss"],
            "take_profit": sim["take_profit"], "exit_price": sim["exit_price"],
            "result": sim["result"], "r_multiple": sim["r_multiple"],
            "pnl_zar": sim["r_multiple"] * costs.risk_per_trade_zar,
            "bars_held": sim["bars_held"], "rule_score": float(ev["rule_score"].iat[i]),
            "session": ev["session"].iat[i], "ambiguous": sim["ambiguous"],
            "features": {k: (None if np.isnan(v) else float(v)) for k, v in zip(snap_cols, snaps[i])},
        })
    return {"trades": trades, "unresolved": n_open, "costs": costs, "spread_price": costs.spread_price}


def label_outcomes(ev: pd.DataFrame, pair: str, cfg: SignalConfig | None = None,
                   spread_price: float | None = None) -> pd.DataFrame:
    """Counterfactual outcome of a long AND a short planned on every bar.

    outcome: +1 target first, -1 stop first, 0 timeout, 2 unresolved (data ended).
    Used for the confusion matrix and as ML labels. Uses exactly the same simulator
    as the backtest, so the two can never disagree about what 'a win' means.
    """
    cfg = cfg or SignalConfig()
    spread = (assumed_spread_pips(pair) * pip_size(pair)) if spread_price is None else spread_price
    o, h, l, c = (ev[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = len(ev)
    cols = {}
    for side, d in (("long", 1), ("short", -1)):
        sl, tp = ev[f"{side}_sl_dist"].to_numpy(float), ev[f"{side}_tp_dist"].to_numpy(float)
        out = np.full(n, 2, dtype=int)
        rr = np.full(n, np.nan)
        bars = np.full(n, np.nan)
        for i in range(n - 1):
            sim = simulate_trade(o, h, l, c, i + 1, d, sl[i], tp[i], spread, cfg.max_hold_bars)
            if sim is None or sim["result"] == "OPEN":
                continue
            out[i] = {"TP": 1, "SL": -1, "TIMEOUT": 0}[sim["result"]]
            rr[i] = sim["r_multiple"]
            bars[i] = sim["bars_held"]
        cols[f"{side}_outcome"], cols[f"{side}_r"], cols[f"{side}_bars"] = out, rr, bars
    return pd.DataFrame(cols, index=ev.index)
