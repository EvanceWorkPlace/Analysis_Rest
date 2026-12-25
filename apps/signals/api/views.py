import pandas as pd
from django.conf import settings
from django.core.cache import cache
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.analysis import sessions
from apps.analysis.config import FOREX_PAIRS, SignalConfig
from apps.market_data.app_id import is_valid_deriv_app_id
from apps.market_data.api.validators import clean_int, clean_pair, clean_timeframe
from apps.market_data.providers.twelvedata import ProviderError
from apps.market_data.services.ingest import ingest_pair
from apps.market_data.services.pipeline import InsufficientData
from apps.market_data.services.quality import data_quality
from apps.ml_engine.models import ModelVersion
from ..models import Signal
from ..services.scanner import analyse, finalise, scan_all


class HeavyThrottle(UserRateThrottle):
    scope = "heavy"


def serialise(s: Signal, full=False) -> dict:
    d = {
        "id": s.id, "pair": s.pair, "timeframe": s.timeframe, "direction": s.direction, "lean": s.lean,
        "gate": s.gate, "gate_text": s.evidence.get("gate_text", ""), "bar_close_time": s.bar_close_time.isoformat(),
        "net_score": s.net_score, "rule_score": s.rule_score, "confidence": s.confidence,
        "confidence_basis": s.confidence_basis, "ml_probability": s.ml_probability,
        "opportunity_score": s.opportunity_score, "entry": s.entry, "stop_loss": s.stop_loss,
        "take_profit": s.take_profit, "risk_pips": s.risk_pips, "risk_reward": s.risk_reward,
        "expected_minutes": s.expected_minutes, "max_minutes": s.max_minutes, "session": s.session,
        "outcome": s.outcome, "has_explanation": bool(s.explanation), "data_age_bars": s.evidence.get("data_age_bars"),
        "spread_price": s.evidence.get("spread_price"), "risk_distance": s.evidence.get("risk_distance"),
    }
    if full:
        d["evidence"] = s.evidence
        d["explanation"] = s.explanation
        d["explanation_source"] = s.explanation_source
    return d


def rank_key(s: Signal):
    trade = s.direction in ("BUY", "SELL")
    return (0 if trade else 1, -s.opportunity_score if trade else -abs(s.net_score))


class Opportunities(APIView):
    def get(self, request):
        tf = clean_timeframe(request.query_params.get("timeframe", settings.SCAN_TIMEFRAME))
        pairs = settings.ACTIVE_PAIRS
        latest = []
        for p in pairs:
            s = Signal.objects.filter(pair=p, timeframe=tf).order_by("-bar_open_time").first()
            if s:
                latest.append(s)
        latest.sort(key=rank_key)
        return Response({
            "timeframe": tf, "count": len(latest), "missing": [p for p in pairs if p not in {s.pair for s in latest}],
            "now_sast": sessions.format_sast(pd.Timestamp.now(tz="UTC"), "%Y-%m-%d %H:%M:%S"),
            "opportunities": [serialise(s) for s in latest],
        })


class Scan(APIView):
    throttle_classes = [HeavyThrottle]

    def post(self, request):
        tf = clean_timeframe(request.data.get("timeframe", settings.SCAN_TIMEFRAME))
        raw = request.data.get("pairs") or settings.ACTIVE_PAIRS
        if not isinstance(raw, list) or len(raw) > len(FOREX_PAIRS):
            return Response({"detail": "pairs must be a list of pair names."}, status=400)
        pairs = [clean_pair(p) for p in raw]
        refresh_errors = {}
        for pair in pairs:
            if not cache.add(f"price-refresh:{pair}:{tf}", True, timeout=60):
                continue
            try:
                ingest_pair(pair, tf, outputsize=500)
            except ProviderError as exc:
                refresh_errors[pair] = str(exc)
        out = scan_all(pairs, tf)
        out["errors"].update(refresh_errors)
        out["signals"].sort(key=rank_key)
        return Response({"scanned": len(out["signals"]), "errors": out["errors"],
                         "opportunities": [serialise(s) for s in out["signals"]]})


class SignalDetail(APIView):
    def get(self, request, pk):
        try:
            return Response(serialise(Signal.objects.get(pk=pk), full=True))
        except Signal.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)


class Chart(APIView):
    """Candles + overlays + the freshly computed decision. Computed on the fly; nothing is stored."""

    def get(self, request):
        pair = clean_pair(request.query_params.get("pair"))
        tf = clean_timeframe(request.query_params.get("timeframe", settings.SCAN_TIMEFRAME))
        limit = clean_int(request.query_params.get("limit"), "limit", 250, 50, 500)
        refresh_error = False
        if request.query_params.get("refresh") == "1":
            if cache.add(f"price-refresh:{pair}:{tf}", True, timeout=60):
                try:
                    ingest_pair(pair, tf, outputsize=500)
                except ProviderError:
                    refresh_error = True
        try:
            ev, sig, ml_info, stats, cfg = analyse(pair, tf)
        except InsufficientData as exc:
            return Response({"detail": str(exc)}, status=422)
        sig = finalise(sig, ml_info, stats, cfg)
        view = ev.iloc[-limit:]

        def series(col):
            return [{"time": int(t.timestamp()), "value": float(v)} for t, v in view[col].items() if v == v]

        markers = []
        for t, r in view.iterrows():
            ts = int(t.timestamp())
            if r.pattern and r.pattern_dir != 0:
                markers.append({"time": ts, "kind": "pattern", "dir": int(r.pattern_dir), "text": r.pattern.replace("_", " ")})
            if r.choch != 0:
                markers.append({"time": ts, "kind": "choch", "dir": int(r.choch), "text": "CHoCH"})
            elif r.bos != 0:
                markers.append({"time": ts, "kind": "bos", "dir": int(r.bos), "text": "BOS"})
            if r.sweep != 0:
                markers.append({"time": ts, "kind": "sweep", "dir": int(r.sweep), "text": "sweep"})
        return Response({
            "pair": pair, "timeframe": tf, "signal": sig,
            "refresh_error": refresh_error,
            "candles": [{"time": int(t.timestamp()), "open": r.open, "high": r.high, "low": r.low, "close": r.close}
                        for t, r in view.iterrows()],
            "overlays": {c: series(c) for c in ("ema20", "ema50", "ema200", "bb_upper", "bb_lower")},
            "markers": markers[-80:],
        })


class Status(APIView):
    def get(self, request):
        tf = settings.SCAN_TIMEFRAME
        mv = ModelVersion.objects.filter(active=True, approved=True).first()
        return Response({
            "clock": sessions.describe(), "session_windows_sast": sessions.session_windows_sast(),
            "scan_timeframe": tf, "active_pairs": settings.ACTIVE_PAIRS,
            "data": [data_quality(p, tf) for p in settings.ACTIVE_PAIRS],
            "ml": {"active_model": mv.name if mv else None,
                   "note": "No approved model: confidence falls back to the uncalibrated confluence score." if not mv else ""},
                 "market_data": {"twelvedata_configured": bool(settings.TWELVE_DATA_API_KEY),
                        "deriv_configured": is_valid_deriv_app_id(settings.DERIV_APP_ID)},
            "llm_provider": settings.LLM_PROVIDER,
            "disclaimer": "Decision support only. Not financial advice. Past results do not guarantee future results.",
        })
