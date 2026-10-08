from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache

from apps.analysis.config import FOREX_PAIRS, TIMEFRAME_MINUTES


@never_cache
@login_required
def index(request):
    return render(request, "dashboard/index.html", {
        "config": {"pairs": FOREX_PAIRS, "active_pairs": settings.ACTIVE_PAIRS,
                   "timeframes": list(TIMEFRAME_MINUTES), "scan_timeframe": settings.SCAN_TIMEFRAME,
                   "risk_zar": settings.RISK_PER_TRADE_ZAR, "account_zar": settings.ACCOUNT_SIZE_ZAR}})
