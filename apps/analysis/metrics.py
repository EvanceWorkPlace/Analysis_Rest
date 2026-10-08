"""Performance and classification metrics. Pure functions, no I/O."""
from __future__ import annotations

import math

import numpy as np


def _profit_factor(r):
    gp = sum(x for x in r if x > 0)
    gl = -sum(x for x in r if x < 0)
    return round(gp / gl, 3) if gl > 0 else None


def bootstrap_ci(values, n_boot: int = 2000, seed: int = 7, alpha: float = 0.05):
    """Percentile bootstrap CI for the mean. Deterministic (fixed seed)."""
    v = np.asarray(values, dtype=float)
    if len(v) < 10:
        return None
    rng = np.random.default_rng(seed)
    means = rng.choice(v, size=(n_boot, len(v)), replace=True).mean(axis=1)
    return [float(np.percentile(means, 100 * alpha / 2)), float(np.percentile(means, 100 * (1 - alpha / 2)))]


def trade_metrics(trades: list[dict], risk_zar: float = 1000.0, account_zar: float = 100_000.0) -> dict:
    r = [float(t["r_multiple"]) for t in trades]
    n = len(r)
    if n == 0:
        return {"trades": 0, "note": "No completed trades."}
    wins = sum(1 for t in trades if t["result"] == "TP")
    losses = sum(1 for t in trades if t["result"] == "SL")
    timeouts = sum(1 for t in trades if t["result"] == "TIMEOUT")
    tp_r = [float(t["r_multiple"]) for t in trades if t["result"] == "TP"]
    sl_r = [float(t["r_multiple"]) for t in trades if t["result"] == "SL"]
    decided = wins + losses
    eq = np.cumsum([0.0] + r)
    peak = np.maximum.accumulate(eq)
    dd_r = float((peak - eq).max())
    streak = best = 0
    for x in r:
        streak = streak + 1 if x <= 0 else 0
        best = max(best, streak)
    mean_r = float(np.mean(r))
    sd = float(np.std(r, ddof=1)) if n > 1 else 0.0
    t_stat = mean_r / (sd / math.sqrt(n)) if sd > 0 else None
    avg_tp = float(np.mean(tp_r)) if tp_r else 0.0
    avg_sl = float(np.mean(sl_r)) if sl_r else -1.0
    # win rate at which TP-vs-SL trades alone would break even (timeouts ignored)
    be = (-avg_sl) / (avg_tp - avg_sl) if tp_r and (avg_tp - avg_sl) > 0 else None
    return {
        "trades": n, "wins": wins, "losses": losses, "timeouts": timeouts,
        "ambiguous_bars": sum(1 for t in trades if t.get("ambiguous")),
        "win_rate": round(100 * wins / n, 2),
        "decided_win_rate": round(100 * wins / decided, 2) if decided else None,
        "timeout_rate": round(100 * timeouts / n, 2),
        "avg_tp_r": round(avg_tp, 3), "avg_sl_r": round(avg_sl, 3),
        "expectancy_r": round(mean_r, 4),
        "expectancy_ci95_r": bootstrap_ci(r),
        "t_stat": None if t_stat is None else round(t_stat, 2),
        "profit_factor": _profit_factor(r),
        "breakeven_decided_win_rate": None if be is None else round(100 * be, 2),
        "total_r": round(float(sum(r)), 2),
        "total_zar": round(float(sum(r)) * risk_zar, 2),
        "return_pct": round(float(sum(r)) * risk_zar / account_zar * 100, 2),
        "max_drawdown_r": round(dd_r, 2),
        "max_drawdown_zar": round(dd_r * risk_zar, 2),
        "max_drawdown_pct": round(dd_r * risk_zar / account_zar * 100, 2),
        "longest_losing_streak": best,
        "avg_bars_held": round(float(np.mean([t["bars_held"] for t in trades])), 1),
        "median_bars_held": float(np.median([t["bars_held"] for t in trades])),
        "risk_per_trade_zar": risk_zar,
    }


def equity_curve(trades: list[dict], risk_zar: float = 1000.0, account_zar: float = 100_000.0) -> list[dict]:
    bal, out = account_zar, []
    for t in trades:
        bal += t["r_multiple"] * risk_zar
        out.append({"time": pd_iso(t["exit_time"]), "balance_zar": round(bal, 2),
                    "cum_r": None})
    cum = 0.0
    for p, t in zip(out, trades):
        cum += t["r_multiple"]
        p["cum_r"] = round(cum, 3)
    return out


def pd_iso(ts) -> str:
    return ts.isoformat() if hasattr(ts, "isoformat") else str(ts)


def chunk_stability(trades: list[dict], parts: int = 4) -> list[dict]:
    """Expectancy in consecutive time slices - a profitable edge should not live in one slice only."""
    if len(trades) < parts * 5:
        return []
    out = []
    for chunk in np.array_split(np.arange(len(trades)), parts):
        sub = [trades[i] for i in chunk]
        r = [t["r_multiple"] for t in sub]
        out.append({"from": pd_iso(sub[0]["entry_time"]), "to": pd_iso(sub[-1]["exit_time"]),
                    "trades": len(sub), "expectancy_r": round(float(np.mean(r)), 3),
                    "win_rate": round(100 * sum(1 for t in sub if t["result"] == "TP") / len(sub), 1)})
    return out


def confusion_metrics(tp: int, fp: int, tn: int, fn: int, breakeven_precision: float | None = None) -> dict:
    total = tp + fp + tn + fn

    def div(a, b):
        return round(a / b, 4) if b else None

    precision, recall, spec = div(tp, tp + fp), div(tp, tp + fn), div(tn, tn + fp)
    f1 = div(2 * tp, 2 * tp + fp + fn)
    denom = math.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
    mcc = round((tp * tn - fp * fn) / denom, 4) if denom else None
    base = div(tp + fn, total)        # share of bars on which a winning trade existed
    return {
        "tp": tp, "fp": fp, "tn": tn, "fn": fn, "total": total,
        "precision": precision, "recall": recall, "specificity": spec,
        "accuracy": div(tp + tn, total), "f1": f1, "mcc": mcc,
        "balanced_accuracy": None if recall is None or spec is None else round((recall + spec) / 2, 4),
        "opportunity_base_rate": base,
        "precision_lift": None if precision is None or not base else round(precision / base, 3),
        "breakeven_precision": breakeven_precision,
        "beats_breakeven": None if precision is None or breakeven_precision is None
        else precision > breakeven_precision,
    }
