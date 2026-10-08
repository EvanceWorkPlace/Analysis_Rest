"""Measured history used for duration estimates and explanations (never guessed)."""
import numpy as np

from ..models import BacktestTrade

MIN_TRADES = 30


def pair_stats(pair: str, timeframe: str, session: str | None = None) -> dict:
    """Aggregate over the most recent backtest run for the pair/timeframe."""
    from ..models import BacktestRun
    run = BacktestRun.objects.filter(pair=pair, timeframe=timeframe).order_by("-created_at").first()
    if run is None:
        return {"available": False, "reason": "No backtest has been run for this pair/timeframe."}
    qs = BacktestTrade.objects.filter(run=run)
    session_used = False
    if session:
        sq = qs.filter(session=session)
        if sq.count() >= MIN_TRADES:
            qs, session_used = sq, True
    rows = list(qs.values_list("result", "r_multiple", "bars_held"))
    if len(rows) < MIN_TRADES:
        return {"available": False, "reason": f"Only {len(rows)} historical trades; need {MIN_TRADES}."}
    tp = sum(1 for r in rows if r[0] == "TP")
    sl = sum(1 for r in rows if r[0] == "SL")
    bars = np.array([r[2] for r in rows], dtype=float)
    return {
        "available": True, "run_id": run.id, "trades": len(rows),
        "decided_win_rate": round(100 * tp / (tp + sl), 1) if (tp + sl) else None,
        "expectancy_r": round(float(np.mean([r[1] for r in rows])), 3),
        "median_bars": float(np.median(bars)), "p75_bars": float(np.percentile(bars, 75)),
        "session_specific": session_used,
    }
