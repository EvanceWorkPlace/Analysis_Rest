from datetime import datetime

from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.market_data.api.validators import clean_float, clean_int, clean_pair, clean_timeframe
from apps.market_data.services.pipeline import InsufficientData
from ..models import BacktestRun
from ..services.runner import ALLOWED_PARAMS, run_and_store


class HeavyThrottle(UserRateThrottle):
    scope = "heavy"


def summary(run):
    return {"id": run.id, "pair": run.pair, "timeframe": run.timeframe, "bars": run.bars,
            "created_at": run.created_at.isoformat(), "metrics": run.metrics, "spread_pips": run.spread_pips,
            "params": run.params, "date_from": run.date_from, "date_to": run.date_to}


def parse_dt(value, name):
    if not value:
        return None
    dt = parse_datetime(str(value))
    if not isinstance(dt, datetime):
        raise ValidationError({name: "Use ISO format, e.g. 2025-01-31T00:00:00Z"})
    return dt


class BacktestListCreate(APIView):
    def get_throttles(self):
        return [HeavyThrottle()] if self.request.method == "POST" else super().get_throttles()

    def get(self, request):
        qs = BacktestRun.objects.all()[:50]
        return Response({"runs": [summary(r) for r in qs]})

    def post(self, request):
        d = request.data
        pair, tf = clean_pair(d.get("pair")), clean_timeframe(d.get("timeframe"))
        params = {}
        bounds = {"entry_threshold": (0.1, 0.9), "target_rr": (1.0, 5.0), "min_rr": (1.0, 5.0),
                  "max_hold_bars": (4, 500), "mtf_veto": (0.1, 1.0), "max_cost_to_risk": (0.02, 1.0)}
        for k in ALLOWED_PARAMS:
            if d.get(k) not in (None, ""):
                lo, hi = bounds[k]
                params[k] = clean_int(d[k], k, 0, lo, hi) if k == "max_hold_bars" else clean_float(d[k], k, 0, lo, hi)
        spread = clean_float(d.get("spread_pips"), "spread_pips", -1, -1, 500)
        try:
            run = run_and_store(
                pair, tf, params, spread_pips=None if spread < 0 else spread,
                risk_zar=clean_float(d.get("risk_per_trade_zar"), "risk_per_trade_zar", 0, 0, 1e7) or None,
                account_zar=clean_float(d.get("account_zar"), "account_zar", 0, 0, 1e9) or None,
                date_from=parse_dt(d.get("date_from"), "date_from"), date_to=parse_dt(d.get("date_to"), "date_to"),
                user=request.user)
        except InsufficientData as exc:
            return Response({"detail": str(exc)}, status=422)
        return Response(summary(run), status=201)


class BacktestDetail(APIView):
    def get(self, request, pk):
        try:
            run = BacktestRun.objects.get(pk=pk)
        except BacktestRun.DoesNotExist:
            return Response({"detail": "Not found."}, status=404)
        trades = list(run.trades.values("direction", "entry_time", "exit_time", "entry_price", "stop_loss",
                                        "take_profit", "exit_price", "result", "r_multiple", "pnl_zar",
                                        "bars_held", "session", "ambiguous")[:500])
        data = summary(run)
        data.update({"by_session": run.by_session, "stability": run.stability, "equity": run.equity,
                     "unresolved_trades": run.unresolved_trades, "risk_per_trade_zar": run.risk_per_trade_zar,
                     "account_zar": run.account_zar, "trades": trades,
                     "assumptions": ["Entry at next bar open", "Spread paid in full",
                                     "Stop assumed first when a bar touches both levels", "One open trade at a time",
                                     "Fixed ZAR risk per trade, no compounding",
                                     "Spread is an assumption - set your broker's real value"]})
        return Response(data)
