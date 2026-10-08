"""
Machine-learning layer: estimates P(planned trade reaches target before stop) for setups
the rule engine has ALREADY proposed. It filters/ranks setups; it never invents trades.

Integrity rules baked in
  * Labels come from the same simulator as the backtest (see backtest.label_outcomes).
  * Chronological train / validation / test split with a purge gap of one trade horizon,
    so no training label overlaps the evaluation period.
  * The decision threshold and the probability calibration are fitted on VALIDATION data
    only. The test set is touched once, for the report.
  * A model is "approved" only if it clears explicit minimum bars on the unseen test slice.
    Noise data is expected to be REJECTED - tests/test_ml.py checks that.
  * With no approved model the application shows "ML: not available". It never fabricates
    a probability.
"""
from __future__ import annotations

import hashlib
import io

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score

from .config import TIMEFRAME_MINUTES

ALIGNED = ["net", "htf_net", "s_trend", "s_momentum", "s_structure", "s_pattern", "s_smc", "s_mtf"]
FEATURE_COLUMNS = (
    ["dist_ema20_atr", "dist_ema50_atr", "dist_ema200_atr", "rsi", "macd_hist_atr", "adx",
     "atr_ratio", "bb_pos", "bb_width", "body_ratio", "upper_wick", "lower_wick",
     "session_quality", "hour_sin", "hour_cos", "dow", "cost_to_risk", "rr",
     "trend_aligned", "bos_aligned", "choch_aligned", "sweep_aligned",
     "fvg_aligned", "ob_aligned", "pattern_aligned", "direction"]
    + [f"{c}_aligned" for c in ALIGNED]
)

MIN_TEST_SAMPLES = 100
MIN_SELECTED = 30
MIN_AUC = 0.55


def build_dataset(ev: pd.DataFrame, labels: pd.DataFrame) -> pd.DataFrame:
    """One row per rule-engine setup (direction != 0) whose outcome is known."""
    d = ev["direction"]
    cand = (d != 0)
    outcome = np.where(d == 1, labels["long_outcome"], np.where(d == -1, labels["short_outcome"], 2))
    r = np.where(d == 1, labels["long_r"], np.where(d == -1, labels["short_r"], np.nan))
    keep = cand & (outcome != 2)
    e = ev[keep]
    dd = e["direction"].to_numpy(float)
    atr = e["atr"].to_numpy(float)
    sast_hour = (e.index.tz_convert("Africa/Johannesburg").hour.to_numpy() +
                 e.index.minute.to_numpy() / 60.0)
    X = pd.DataFrame(index=e.index)
    X["dist_ema20_atr"] = (e.close - e.ema20) / e.atr * dd
    X["dist_ema50_atr"] = (e.close - e.ema50) / e.atr * dd
    X["dist_ema200_atr"] = (e.close - e.ema200) / e.atr * dd
    X["rsi"] = np.where(dd == 1, e.rsi, 100 - e.rsi)       # mirrored so 'high' = favourable
    X["macd_hist_atr"] = e.macd_hist / e.atr * dd
    for c in ("adx", "atr_ratio", "bb_width", "body_ratio", "session_quality"):
        X[c] = e[c]
    X["bb_pos"] = np.where(dd == 1, e.bb_pos, 1 - e.bb_pos)
    X["upper_wick"] = np.where(dd == 1, e.upper_wick, e.lower_wick)
    X["lower_wick"] = np.where(dd == 1, e.lower_wick, e.upper_wick)
    X["hour_sin"], X["hour_cos"] = np.sin(2 * np.pi * sast_hour / 24), np.cos(2 * np.pi * sast_hour / 24)
    X["dow"] = e.index.dayofweek
    X["cost_to_risk"] = e.spread_price / e.sl_dist
    X["rr"] = e.rr
    X["trend_aligned"] = e.trend * dd
    X["bos_aligned"] = e.bos * dd
    X["choch_aligned"] = e.choch * dd
    X["sweep_aligned"] = e.sweep * dd
    X["fvg_aligned"] = e.fvg_retest * dd
    X["ob_aligned"] = e.ob_retest * dd
    X["pattern_aligned"] = e.pattern_dir * e.pattern_strength * dd
    X["direction"] = dd
    for c in ALIGNED:
        col = c if c in e.columns else f"s_{c}"
        X[f"{c}_aligned"] = e[col] * dd
    X = X[FEATURE_COLUMNS].replace([np.inf, -np.inf], np.nan)
    X["y"] = (outcome[keep.to_numpy()] == 1).astype(int)
    X["r"] = r[keep.to_numpy()]
    return X


def features_for_row(ev: pd.DataFrame, i: int, direction: int) -> pd.DataFrame:
    """Feature row for bar ``i`` as if the setup were taken in ``direction`` (+1/-1)."""
    tmp = ev.iloc[[i]].copy()
    tmp["direction"] = direction
    tmp["sl_dist"] = tmp["long_sl_dist" if direction == 1 else "short_sl_dist"]
    tmp["tp_dist"] = tmp["long_tp_dist" if direction == 1 else "short_tp_dist"]
    tmp["rr"] = tmp["tp_dist"] / tmp["sl_dist"]
    fake = pd.DataFrame({"long_outcome": [1], "short_outcome": [1], "long_r": [0.0], "short_r": [0.0]},
                        index=tmp.index)
    return build_dataset(tmp, fake)[FEATURE_COLUMNS]


def _platt_fit(p, y):
    if len(p) < 50 or len(set(y)) < 2:
        return None
    z = np.log(np.clip(p, 1e-6, 1 - 1e-6) / (1 - np.clip(p, 1e-6, 1 - 1e-6))).reshape(-1, 1)
    return LogisticRegression(C=1e6).fit(z, y)


def _platt_apply(platt, p):
    if platt is None:
        return p
    pc = np.clip(p, 1e-6, 1 - 1e-6)
    return platt.predict_proba(np.log(pc / (1 - pc)).reshape(-1, 1))[:, 1]


def _selection_stats(prob, thr, y, r):
    sel = prob >= thr
    n = int(sel.sum())
    if n == 0:
        return {"selected": 0, "precision": None, "expectancy_r": None}
    return {"selected": n, "precision": float(y[sel].mean()),
            "expectancy_r": float(np.nanmean(r[sel]))}


def train(dataset: pd.DataFrame, timeframe: str, horizon_bars: int, seed: int = 42,
          min_samples: int = 400) -> tuple[dict | None, dict]:
    """Train and evaluate. Returns (artifact or None, report)."""
    ds = dataset.dropna(subset=["y"]).sort_index()
    report: dict = {"samples": int(len(ds)), "approved": False, "reasons": []}
    if len(ds) < min_samples:
        report["reasons"].append(f"Only {len(ds)} labelled setups; need at least {min_samples}.")
        return None, report
    if ds["y"].nunique() < 2:
        report["reasons"].append("Only one outcome class present.")
        return None, report

    purge = pd.Timedelta(minutes=TIMEFRAME_MINUTES[timeframe] * horizon_bars)
    t = ds.index
    q70, q85 = t[int(len(ds) * 0.70)], t[int(len(ds) * 0.85)]
    train_m = t < (q70 - purge)
    val_m = (t >= q70) & (t < (q85 - purge))
    test_m = t >= q85
    tr, va, te = ds[train_m], ds[val_m], ds[test_m]
    report["split"] = {"train": len(tr), "validation": len(va), "test": len(te),
                       "purge_minutes": purge.total_seconds() / 60,
                       "train_end": str(tr.index.max()) if len(tr) else None,
                       "test_start": str(te.index.min()) if len(te) else None}
    if min(len(tr), len(va), len(te)) < 30 or tr["y"].nunique() < 2:
        report["reasons"].append("A split is too small to train or evaluate reliably.")
        return None, report

    model = HistGradientBoostingClassifier(
        max_depth=3, learning_rate=0.05, max_iter=150, min_samples_leaf=40,
        l2_regularization=1.0, random_state=seed)
    model.fit(tr[FEATURE_COLUMNS], tr["y"])

    p_val_raw = model.predict_proba(va[FEATURE_COLUMNS])[:, 1]
    platt = _platt_fit(p_val_raw, va["y"].to_numpy())
    p_val = _platt_apply(platt, p_val_raw)
    report["calibrated"] = platt is not None

    # threshold chosen on VALIDATION only, requiring a reasonable number of selected setups
    best_thr, best_exp = None, -np.inf
    for thr in np.arange(0.30, 0.80, 0.025):
        st = _selection_stats(p_val, thr, va["y"].to_numpy(), va["r"].to_numpy(float))
        if st["selected"] >= max(20, int(0.10 * len(va))) and st["expectancy_r"] is not None \
                and st["expectancy_r"] > best_exp:
            best_thr, best_exp = float(thr), st["expectancy_r"]
    if best_thr is None:
        best_thr = float(np.clip(np.quantile(p_val, 0.7), 0.30, 0.80))
    report["threshold"] = round(best_thr, 3)

    p_te = _platt_apply(platt, model.predict_proba(te[FEATURE_COLUMNS])[:, 1])
    y_te, r_te = te["y"].to_numpy(), te["r"].to_numpy(float)
    auc = float(roc_auc_score(y_te, p_te)) if len(set(y_te)) > 1 else None
    sel = p_te >= best_thr
    tp = int((sel & (y_te == 1)).sum())
    fp = int((sel & (y_te == 0)).sum())
    fn = int((~sel & (y_te == 1)).sum())
    tn = int((~sel & (y_te == 0)).sum())
    base_exp = float(np.nanmean(r_te))
    sel_stats = _selection_stats(p_te, best_thr, y_te, r_te)
    report["test"] = {
        "n": int(len(te)), "roc_auc": None if auc is None else round(auc, 4),
        "brier": round(float(brier_score_loss(y_te, p_te)), 4),
        "log_loss": round(float(log_loss(y_te, np.clip(p_te, 1e-6, 1 - 1e-6), labels=[0, 1])), 4),
        "baseline_win_rate": round(float(y_te.mean()), 4), "baseline_expectancy_r": round(base_exp, 4),
        "selected": sel_stats["selected"],
        "selected_precision": None if sel_stats["precision"] is None else round(sel_stats["precision"], 4),
        "selected_expectancy_r": None if sel_stats["expectancy_r"] is None else round(sel_stats["expectancy_r"], 4),
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
    }

    reasons = []
    if len(te) < MIN_TEST_SAMPLES:
        reasons.append(f"Test slice has {len(te)} setups; need {MIN_TEST_SAMPLES}.")
    if sel_stats["selected"] < MIN_SELECTED:
        reasons.append(f"Only {sel_stats['selected']} test setups pass the threshold; need {MIN_SELECTED}.")
    if auc is None or auc < MIN_AUC:
        reasons.append(f"Test ROC-AUC {auc if auc is None else round(auc, 3)} is below {MIN_AUC}.")
    if sel_stats["expectancy_r"] is None or sel_stats["expectancy_r"] <= max(0.0, base_exp):
        reasons.append("Selected setups do not beat the baseline and break-even on the test slice.")
    report["reasons"] = reasons
    report["approved"] = not reasons

    artifact = {"model": model, "platt": platt, "features": FEATURE_COLUMNS,
                "threshold": best_thr, "timeframe": timeframe}
    return artifact, report


def predict_proba(artifact: dict, X: pd.DataFrame) -> np.ndarray:
    raw = artifact["model"].predict_proba(X[artifact["features"]])[:, 1]
    return _platt_apply(artifact["platt"], raw)


def dump_artifact(artifact: dict, path) -> str:
    """Write the artifact and return its SHA-256 (stored in the DB and verified on load)."""
    buf = io.BytesIO()
    joblib.dump(artifact, buf)
    data = buf.getvalue()
    with open(path, "wb") as fh:
        fh.write(data)
    return hashlib.sha256(data).hexdigest()


def load_artifact(path, expected_sha256: str) -> dict:
    """Load only if the file hash matches the registered value (pickle is code execution)."""
    with open(path, "rb") as fh:
        data = fh.read()
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError("Model file hash mismatch - refusing to load.")
    return joblib.load(io.BytesIO(data))
