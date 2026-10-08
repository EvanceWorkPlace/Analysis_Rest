from django.db.models import Count
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.backtesting.api.views import parse_dt
from apps.market_data.api.validators import clean_float, clean_pair, clean_timeframe
from apps.market_data.services.pipeline import InsufficientData
from apps.signals.models import Signal
from ..models import ValidationRun
from ..services.runner import run_validation

DEFINITIONS = {
    "true_positive": "BUY/SELL signal whose planned trade reached its target before its stop.",
    "false_positive": "BUY/SELL signal that hit its stop first, or timed out without reaching the target.",
    "false_negative": "WAIT on a bar where a long or short planned on that bar would have reached its target first.",
    "true_negative": "WAIT on a bar where neither side would have worked.",
    "excluded": "Bars while the market was closed, during indicator warm-up, or whose outcome is not yet known.",
}


def serialise(r):
    return {"id": r.id, "pair": r.pair, "timeframe": r.timeframe, "bars": r.bars, "created_at": r.created_at.isoformat(),
            "period_from": r.period_from, "period_to": r.period_to, "params": r.params, "result": r.result,
            "definitions": DEFINITIONS}


class HeavyThrottle(UserRateThrottle):
    scope = "heavy"


class RunValidation(APIView):
    throttle_classes = [HeavyThrottle]

    def post(self, request):
        d = request.data
        pair, tf = clean_pair(d.get("pair")), clean_timeframe(d.get("timeframe"))
        params = {}
        if d.get("entry_threshold") not in (None, ""):
            params["entry_threshold"] = clean_float(d["entry_threshold"], "entry_threshold", 0.35, 0.1, 0.9)
        try:
            run = run_validation(pair, tf, params, parse_dt(d.get("date_from"), "date_from"),
                                 parse_dt(d.get("date_to"), "date_to"), user=request.user)
        except InsufficientData as exc:
            return Response({"detail": str(exc)}, status=422)
        return Response(serialise(run), status=201)


class LatestValidation(APIView):
    def get(self, request):
        qs = ValidationRun.objects.all()
        if request.query_params.get("pair"):
            qs = qs.filter(pair=clean_pair(request.query_params["pair"]))
        if request.query_params.get("timeframe"):
            qs = qs.filter(timeframe=clean_timeframe(request.query_params["timeframe"]))
        run = qs.first()
        return Response({"run": serialise(run) if run else None, "definitions": DEFINITIONS})


class ForwardResults(APIView):
    """Live forward test: how stored signals actually played out on candles that arrived afterwards."""

    def get(self, request):
        rows = Signal.objects.exclude(outcome__in=["NA", "PENDING"]).values("outcome").annotate(n=Count("id"))
        counts = {r["outcome"]: r["n"] for r in rows}
        pending = Signal.objects.filter(outcome="PENDING").count()
        decided = counts.get("TP", 0) + counts.get("SL", 0)
        return Response({
            "resolved": counts, "pending": pending,
            "decided_win_rate": round(100 * counts.get("TP", 0) / decided, 1) if decided else None,
            "note": "Small samples are noise: treat anything under ~100 resolved signals as anecdotal.",
        })
