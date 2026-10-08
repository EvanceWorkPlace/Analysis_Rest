"""
Rule-based signal engine: confluence scoring, hard gates, and trade planning.

Design rules
  * Everything is vectorised over bars and causal (bar t uses data <= t).
  * ``rule_score`` (0-100) measures how much evidence agrees. It is NOT a
    probability of winning. Probabilities only come from a validated ML model or
    from measured historical win rates, and are labelled as such.
  * The engine prefers WAIT. Any failed gate turns a signal into WAIT and
    records the reason, which the UI and the AI explanation both display.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import SignalConfig, assumed_spread_pips, pip_size

GATE_TEXT = {
    "warmup": "Not enough history for all indicators yet.",
    "market_closed": "Market is closed.",
    "rollover": "Daily rollover window - spreads are unreliable.",
    "dead_market": "Volatility is far below normal; moves are unlikely to reach the target.",
    "wild_market": "Volatility is far above normal; stops are unreliable.",
    "weak_signal": "Evidence does not agree strongly enough.",
    "htf_veto": "Higher timeframes point the other way.",
    "cost": "Spread is too large relative to the stop distance.",
    "target_blocked": "Nearest opposing structure sits inside the profit target.",
    "bad_plan": "Could not form a valid stop/target.",
    "ml_rejected": "The validated ML filter rates this setup below its approval threshold.",
    "stale_data": "Latest candle is out of date; refresh market data before trusting this.",
}


def _sgn(x):
    return np.sign(np.nan_to_num(x))


def component_scores(f: pd.DataFrame, cfg: SignalConfig) -> pd.DataFrame:
    """Each directional component is in [-1, +1]; positive = bullish."""
    s = pd.DataFrame(index=f.index)

    stack = np.where((f.ema20 > f.ema50) & (f.ema50 > f.ema200), 1.0,
                     np.where((f.ema20 < f.ema50) & (f.ema50 < f.ema200), -1.0, 0.0))
    side = _sgn(f.close - f.ema200)
    adx_boost = np.clip(np.nan_to_num(f.adx) / 40.0, 0.4, 1.0)   # weak trend -> less credit
    s["trend"] = (0.7 * stack + 0.3 * side) * adx_boost

    rsi = np.nan_to_num(f.rsi, nan=50.0)
    rsi_dir = np.where((rsi >= 50) & (rsi <= 70), (rsi - 50) / 20.0,
                       np.where((rsi < 50) & (rsi >= 30), (rsi - 50) / 20.0, 0.0))
    # extremes (>70 / <30) are exhaustion risk, not momentum: contribute nothing
    macd_dir = _sgn(f.macd_hist) * (0.5 + 0.5 * (np.abs(np.nan_to_num(f.macd_hist)) >
                                                  np.abs(np.nan_to_num(f.macd_hist.shift(1)))))
    s["momentum"] = 0.5 * rsi_dir + 0.5 * macd_dir

    fresh = np.clip(1.0 - f.bars_since_break.clip(upper=9999) / max(cfg.structure_memory, 1), 0.0, 1.0)
    brk = (f.bos + f.choch).clip(-1, 1)
    last_break_dir = pd.Series(np.where(brk != 0, brk, np.nan), index=f.index).ffill().fillna(0.0)
    s["structure"] = 0.6 * f.trend + 0.4 * last_break_dir * fresh

    s["pattern"] = f.pattern_dir * f.pattern_strength

    smc = (0.5 * f.sweep + 0.3 * f.fvg_retest + 0.2 * f.ob_retest)
    s["smc"] = smc.clip(-1, 1)

    s["mtf"] = f.htf_net.fillna(0.0).clip(-1, 1)
    return s


def plan_distances(f: pd.DataFrame, cfg: SignalConfig) -> pd.DataFrame:
    """Stop/target distances for a long and for a short taken at the close of each bar.

    The stop sits beyond the last confirmed swing, bounded to [sl_atr_min, sl_atr_max] ATRs.
    The target is ``target_rr`` times the risk. The nearest opposing swing is reported so a
    blocked target can be detected.
    """
    a = f["atr"]
    out = pd.DataFrame(index=f.index)
    d_long = f.close - (f.swing_low - 0.25 * a)
    d_short = (f.swing_high + 0.25 * a) - f.close
    for name, d in (("long", d_long), ("short", d_short)):
        d = d.where(d > 0, cfg.sl_atr_default * a)
        d = d.clip(lower=cfg.sl_atr_min * a, upper=cfg.sl_atr_max * a)
        out[f"{name}_sl_dist"] = d
        out[f"{name}_tp_dist"] = cfg.target_rr * d
    out["long_room"] = f.swing_high - f.close      # distance up to the last swing high
    out["short_room"] = f.close - f.swing_low
    return out


def evaluate(f: pd.DataFrame, pair: str, cfg: SignalConfig | None = None,
             spread_pips: float | None = None) -> pd.DataFrame:
    """Attach scores, direction, gates and plan columns to a feature frame."""
    cfg = cfg or SignalConfig()
    spread = (assumed_spread_pips(pair) if spread_pips is None else spread_pips) * pip_size(pair)
    comp = component_scores(f, cfg)
    w = cfg.weights()
    net = sum(comp[k] * w[k] for k in w)

    out = f.copy()
    for k in comp:
        out[f"s_{k}"] = comp[k]
    out["net"] = net.clip(-1, 1)
    plan = plan_distances(f, cfg)
    out = out.join(plan)

    direction = np.where(out.net >= cfg.entry_threshold, 1,
                         np.where(out.net <= -cfg.entry_threshold, -1, 0))
    reason = np.array([""] * len(out), dtype=object)

    def veto(mask, code):
        nonlocal direction, reason
        m = mask.to_numpy() if hasattr(mask, "to_numpy") else mask
        hit = m & (direction != 0) & (reason == "")
        reason[hit] = code
        direction = np.where(hit, 0, direction)

    ready = out[["ema200", "atr", "rsi", "macd_hist", "swing_high", "swing_low", "atr_ratio"]].notna().all(axis=1)
    weak = (direction == 0) & ready.to_numpy()
    reason[weak] = "weak_signal"
    reason[~ready.to_numpy()] = "warmup"

    veto(~out.market_open, "market_closed")
    if cfg.block_rollover:
        veto(out.rollover, "rollover")
    veto(out.atr_ratio < cfg.atr_floor_ratio, "dead_market")
    veto(out.atr_ratio > cfg.atr_ceiling_ratio, "wild_market")
    veto(((direction == 1) & (out.htf_net < -cfg.mtf_veto)) |
         ((direction == -1) & (out.htf_net > cfg.mtf_veto)), "htf_veto")

    sl = np.where(direction == 1, out.long_sl_dist, out.short_sl_dist)
    tp = np.where(direction == 1, out.long_tp_dist, out.short_tp_dist)
    room = np.where(direction == 1, out.long_room, out.short_room)
    sl = pd.Series(sl, index=out.index)
    tp = pd.Series(tp, index=out.index)
    veto((spread > cfg.max_cost_to_risk * sl), "cost")
    veto(pd.Series((room > 0) & (room < cfg.min_rr * sl), index=out.index), "target_blocked")
    veto((sl <= 0) | sl.isna(), "bad_plan")

    out["direction"] = direction
    out["gate"] = reason
    out["sl_dist"] = np.where(direction != 0, sl, np.nan)
    out["tp_dist"] = np.where(direction != 0, tp, np.nan)
    out["rr"] = np.where(direction != 0, tp / sl.replace(0, np.nan), np.nan)
    out["rule_score"] = np.where(direction != 0, (out.net.abs() * 100).round(1), 0.0)
    out["spread_price"] = spread
    out.attrs.update(f.attrs)
    return out


def signal_for_bar(ev: pd.DataFrame, i: int = -1, cfg: SignalConfig | None = None) -> dict:
    """Describe the decision on bar ``i`` (default: latest CLOSED bar) as plain data."""
    cfg = cfg or SignalConfig()
    r = ev.iloc[i]
    pair = ev.attrs.get("pair", "")
    direction = int(r.direction)
    label = {1: "BUY", -1: "SELL", 0: "WAIT"}[direction]
    entry = float(r.close)
    sl = tp = None
    if direction:
        sl = entry - direction * float(r.sl_dist)
        tp = entry + direction * float(r.tp_dist)
    # what would have been decided on the strongest side even though we WAIT
    lean = "BUY" if r.net > 0 else "SELL" if r.net < 0 else "NEUTRAL"
    pips = pip_size(pair) if pair else 0.0001
    comps = {k: round(float(r[f"s_{k}"]), 3) for k in cfg.weights()}
    bar_close = ev.index[i] + pd.Timedelta(minutes=_tf_minutes(ev))
    return {
        "pair": pair,
        "timeframe": ev.attrs.get("timeframe", ""),
        "bar_open_time": ev.index[i].isoformat(),
        "bar_close_time": bar_close.isoformat(),
        "direction": label,
        "lean": lean,
        "net_score": round(float(r.net), 4),
        "rule_score": float(r.rule_score),
        "gate": r.gate,
        "gate_text": GATE_TEXT.get(r.gate, ""),
        "entry": entry if direction else None,
        "reference_price": entry,
        "stop_loss": sl,
        "take_profit": tp,
        "risk_distance": float(r.sl_dist) if direction else None,
        "risk_pips": float(r.sl_dist) / pips if direction else None,
        "risk_reward": float(r.rr) if direction else None,
        "atr": None if np.isnan(r.atr) else float(r.atr),
        "spread_price": float(r.spread_price),
        "session": r.session,
        "components": comps,
        "htf": {c.replace("htf_", ""): (None if np.isnan(r[c]) else round(float(r[c]), 3))
                for c in ev.columns if c.startswith("htf_") and c not in ("htf_net", "htf_coverage")},
        "htf_net": None if np.isnan(r.htf_net) else round(float(r.htf_net), 3),
        "pattern": r.pattern or None,
        "pattern_strength": round(float(r.pattern_strength), 3),
        "structure": {
            "trend": int(r.trend), "bos": int(r.bos), "choch": int(r.choch),
            "sweep": int(r.sweep), "fvg_retest": int(r.fvg_retest), "ob_retest": int(r.ob_retest),
            "swing_high": None if np.isnan(r.swing_high) else float(r.swing_high),
            "swing_low": None if np.isnan(r.swing_low) else float(r.swing_low),
        },
        "indicators": {k: (None if np.isnan(r[k]) else round(float(r[k]), 6))
                       for k in ("ema20", "ema50", "ema200", "rsi", "macd", "macd_signal",
                                 "macd_hist", "atr", "adx", "bb_upper", "bb_middle", "bb_lower")},
    }


def _tf_minutes(ev: pd.DataFrame) -> int:
    from .config import TIMEFRAME_MINUTES
    return TIMEFRAME_MINUTES.get(ev.attrs.get("timeframe", "15m"), 15)
