"""Resolve stored BUY/SELL signals against candles that arrived AFTER they were issued (live forward test)."""
from apps.analysis.backtest import simulate_trade
from apps.analysis.config import SignalConfig, assumed_spread_pips, pip_size
from apps.market_data.services.repository import load_candles
from ..models import Signal


def resolve_pending(limit: int = 500) -> dict:
    cfg = SignalConfig()
    done = still = 0
    for s in Signal.objects.filter(outcome="PENDING").order_by("bar_open_time")[:limit]:
        df = load_candles(s.pair, s.timeframe, since=s.bar_open_time)
        if len(df) < 2 or df.index[0].to_pydatetime() != s.bar_open_time:
            still += 1
            continue
        d = 1 if s.direction == "BUY" else -1
        risk = s.evidence.get("risk_distance")
        if not risk or not s.risk_reward:
            still += 1
            continue
        o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        sim = simulate_trade(o, h, l, c, 1, d, float(risk), float(risk) * float(s.risk_reward),
                             assumed_spread_pips(s.pair) * pip_size(s.pair), cfg.max_hold_bars)
        if sim is None or sim["result"] == "OPEN":
            still += 1
            continue
        s.outcome, s.outcome_r = sim["result"], round(sim["r_multiple"], 4)
        s.resolved_at = df.index[sim["exit_index"]].to_pydatetime()
        s.save(update_fields=["outcome", "outcome_r", "resolved_at"])
        done += 1
    return {"resolved": done, "pending": still}
