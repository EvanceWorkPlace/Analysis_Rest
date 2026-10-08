"""
Bar-level validation: how often is a BUY/SELL right, and what do WAITs miss?

Definitions (stated on the dashboard too):
  Predicted positive = the engine said BUY or SELL on a bar.
    True positive  : the planned trade reached its target before its stop.
    False positive : it hit its stop first, or timed out without reaching the target.
  Predicted negative = the engine said WAIT.
    False negative : a long OR a short planned on that bar would have reached its target
                     first (an opportunity that was skipped).
    True negative  : neither side would have worked.
Bars when the market was closed, during indicator warm-up, or whose outcome is not yet known
(end of data) are excluded and counted in ``excluded``.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .metrics import confusion_metrics


def confusion_matrix_from_labels(ev: pd.DataFrame, labels: pd.DataFrame,
                                 target_rr: float = 2.0) -> dict:
    d = ev["direction"].to_numpy(int)
    lo, so = labels["long_outcome"].to_numpy(int), labels["short_outcome"].to_numpy(int)
    usable = (~ev["gate"].isin(["warmup", "market_closed"]).to_numpy())
    resolved_long, resolved_short = lo != 2, so != 2
    pred_pos = d != 0
    realised = np.where(d == 1, lo, np.where(d == -1, so, 0))
    resolved = np.where(pred_pos, np.where(d == 1, resolved_long, resolved_short),
                        resolved_long & resolved_short)
    keep = usable & resolved
    pos, neg = pred_pos & keep, (~pred_pos) & keep
    tp = int(((realised == 1) & pos).sum())
    fp = int(((realised != 1) & pos).sum())
    opportunity = ((lo == 1) | (so == 1))
    fn = int((opportunity & neg).sum())
    tn = int(((~opportunity) & neg).sum())

    # break-even precision using the average realised R of winning/losing planned trades
    wins_r = np.concatenate([labels["long_r"][lo == 1].dropna(), labels["short_r"][so == 1].dropna()])
    avg_w = float(wins_r.mean()) if len(wins_r) else target_rr
    be = round(1.0 / (1.0 + avg_w), 4)
    res = confusion_metrics(tp, fp, tn, fn, breakeven_precision=be)
    realised_r = np.where(d == 1, labels["long_r"].to_numpy(float), labels["short_r"].to_numpy(float))
    prof = pos & (realised_r > 0)
    res["signals_profitable_rate"] = round(float(prof.sum() / pos.sum()), 4) if pos.sum() else None
    res["signals_timeout_rate"] = round(float((pos & (realised == 0)).sum() / pos.sum()), 4) if pos.sum() else None
    res["excluded"] = {"unusable_or_closed": int((~usable).sum()),
                       "unresolved_at_data_end": int((usable & ~resolved).sum())}
    res["by_direction"] = {}
    for name, val, outc in (("BUY", 1, lo), ("SELL", -1, so)):
        m = (d == val) & keep
        t = int(((outc == 1) & m).sum())
        res["by_direction"][name] = {"signals": int(m.sum()), "true_positive": t,
                                     "false_positive": int(m.sum()) - t}
    return res
