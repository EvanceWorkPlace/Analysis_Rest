import logging

import pandas as pd
from django.conf import settings

from apps.analysis.config import TIMEFRAME_MINUTES, SignalConfig
from apps.analysis.sessions import market_open_mask
from apps.analysis.signals import GATE_TEXT, signal_for_bar
from apps.backtesting.services.stats import pair_stats
from apps.market_data.services.pipeline import InsufficientData, build_evaluated
from apps.ml_engine.services.registry import score_setup
from ..models import Signal

log = logging.getLogger(__name__)


def _to_wait(sig: dict, gate: str, text: str | None = None) -> dict:
    sig = dict(sig)
    sig.update(direction="WAIT", gate=gate, gate_text=text or GATE_TEXT.get(gate, ""), entry=None, stop_loss=None,
               take_profit=None, risk_distance=None, risk_pips=None, risk_reward=None, rule_score=0.0)
    return sig


def analyse(pair: str, timeframe: str, cfg: SignalConfig | None = None, max_bars: int = 3000, now=None):
    """Evaluate the latest CLOSED bar. Returns (evaluated_frame, signal_dict, ml_info, stats)."""
    cfg = cfg or SignalConfig()
    ev = build_evaluated(pair, timeframe, cfg, max_bars=max_bars)
    sig = signal_for_bar(ev, -1, cfg)
    now = now or pd.Timestamp.now(tz="UTC")
    step = pd.Timedelta(minutes=TIMEFRAME_MINUTES[timeframe])
    age_bars = (now - pd.Timestamp(sig["bar_close_time"])) / step
    sig["data_age_bars"] = round(float(age_bars), 2)
    if age_bars > settings.STALE_AFTER_BARS:
        closed = not bool(market_open_mask(pd.DatetimeIndex([now]), pair)[0])
        sig = _to_wait(sig, "market_closed" if closed else "stale_data",
                       "Market is closed; showing the last completed bar." if closed else None)

    ml_info = {"available": False}
    if sig["direction"] != "WAIT":
        d = 1 if sig["direction"] == "BUY" else -1
        ml_info = score_setup(ev, len(ev) - 1, d, timeframe)
        if ml_info.get("available") and not ml_info["passes_threshold"]:
            sig = _to_wait(sig, "ml_rejected")

    stats = pair_stats(pair, timeframe, sig["session"])
    return ev, sig, ml_info, stats, cfg


def finalise(sig: dict, ml_info: dict, stats: dict, cfg: SignalConfig) -> dict:
    """Add confidence, duration and ranking fields. Nothing here is invented: each is measured or null."""
    tf_min = TIMEFRAME_MINUTES[sig["timeframe"]]
    trade = sig["direction"] in ("BUY", "SELL")
    if trade and ml_info.get("available"):
        conf, basis = round(ml_info["probability"] * 100, 1), "ml_calibrated_probability"
    elif trade:
        conf, basis = sig["rule_score"], "confluence_score_uncalibrated"
    else:
        conf, basis = None, ""
    sig["confidence"], sig["confidence_basis"] = conf, basis
    sig["ml"] = ml_info
    sig["history"] = stats
    sig["max_minutes"] = int(cfg.max_hold_bars * tf_min)
    sig["expected_minutes"] = int(stats["median_bars"] * tf_min) if trade and stats.get("available") else None
    sig["expected_minutes_p75"] = int(stats["p75_bars"] * tf_min) if trade and stats.get("available") else None
    if trade:
        quality = {"London-New York": .9, "London": .8, "New York": .75}.get(sig["session"], .5)
        sig["opportunity_score"] = round(0.6 * conf + 0.2 * min(sig["risk_reward"], 3) / 3 * 100 + 0.2 * quality * 100, 1)
    else:
        sig["opportunity_score"] = 0.0
    return sig


def scan_pair(pair: str, timeframe: str, cfg: SignalConfig | None = None) -> Signal:
    ev, sig, ml_info, stats, cfg = analyse(pair, timeframe, cfg)
    sig = finalise(sig, ml_info, stats, cfg)
    trade = sig["direction"] in ("BUY", "SELL")
    obj, created = Signal.objects.update_or_create(
        pair=pair, timeframe=timeframe, bar_open_time=pd.Timestamp(sig["bar_open_time"]).to_pydatetime(),
        defaults=dict(
            bar_close_time=pd.Timestamp(sig["bar_close_time"]).to_pydatetime(), direction=sig["direction"],
            lean=sig["lean"], gate=sig["gate"], net_score=sig["net_score"], rule_score=sig["rule_score"],
            confidence=sig["confidence"], confidence_basis=sig["confidence_basis"],
            ml_probability=ml_info.get("probability"), opportunity_score=sig["opportunity_score"],
            entry=sig["entry"], stop_loss=sig["stop_loss"], take_profit=sig["take_profit"],
            risk_pips=sig["risk_pips"], risk_reward=sig["risk_reward"], expected_minutes=sig["expected_minutes"],
            max_minutes=sig["max_minutes"], session=sig["session"], evidence=sig))
    if created:
        obj.outcome = "PENDING" if trade else "NA"
        obj.save(update_fields=["outcome"])
    elif not trade and obj.outcome == "PENDING":
        obj.outcome = "NA"                      # a later re-scan downgraded it (stale / ML filter)
        obj.save(update_fields=["outcome"])
    return obj


def scan_all(pairs: list[str], timeframe: str) -> dict:
    results, errors = [], {}
    for pair in pairs:
        try:
            results.append(scan_pair(pair, timeframe))
        except InsufficientData as exc:
            errors[pair] = str(exc)
        except Exception as exc:                # keep scanning other pairs; surface the problem
            log.exception("scan failed for %s", pair)
            errors[pair] = f"Unexpected error: {exc.__class__.__name__}"
    return {"signals": results, "errors": errors}
