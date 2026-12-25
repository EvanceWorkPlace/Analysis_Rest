from django.conf import settings
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.analysis.config import TIMEFRAME_MINUTES, pip_size, assumed_spread_pips
from apps.market_data.services.catalog import get_market_catalog
from ..services.quality import data_quality
from ..services.repository import load_candles
from .validators import clean_int, clean_pair, clean_timeframe


class PairsView(APIView):
    def get(self, request):
        catalog = get_market_catalog(refresh=request.query_params.get("refresh") == "1")
        symbols = sorted({item["symbol"] for group in catalog["markets"] for item in group["symbols"]})
        return Response({
            "pairs": [{"pair": p, "active": p in settings.ACTIVE_PAIRS, "pip_size": pip_size(p),
                       "assumed_spread_pips": assumed_spread_pips(p), "zar": p.endswith("/ZAR") or p.startswith("ZAR/")}
                      for p in symbols],
            "markets": catalog["markets"], "catalog_source": catalog["source"],
            "catalog_error": catalog["error"],
            "timeframes": list(TIMEFRAME_MINUTES), "scan_timeframe": settings.SCAN_TIMEFRAME,
        })


class CandlesView(APIView):
    def get(self, request):
        pair = clean_pair(request.query_params.get("pair"))
        tf = clean_timeframe(request.query_params.get("timeframe"))
        limit = clean_int(request.query_params.get("limit"), "limit", 300, 10, 2000)
        df = load_candles(pair, tf, limit=limit)
        rows = [{"time": int(ts.timestamp()), "open": r.open, "high": r.high, "low": r.low,
                 "close": r.close, "volume": r.volume} for ts, r in df.iterrows()]
        return Response({"pair": pair, "timeframe": tf, "count": len(rows), "candles": rows})


class QualityView(APIView):
    def get(self, request):
        tf = clean_timeframe(request.query_params.get("timeframe", settings.SCAN_TIMEFRAME))
        pairs = [clean_pair(request.query_params["pair"])] if request.query_params.get("pair") else settings.ACTIVE_PAIRS
        return Response({"timeframe": tf, "reports": [data_quality(p, tf) for p in pairs]})
