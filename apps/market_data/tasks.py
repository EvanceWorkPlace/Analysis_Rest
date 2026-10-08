from celery import shared_task
from django.conf import settings

from .services.ingest import ingest_pair
from apps.analysis.config import context_timeframes


@shared_task
def ingest_all():
    out = {}
    for pair in settings.ACTIVE_PAIRS:
        for tf in [settings.SCAN_TIMEFRAME] + context_timeframes(settings.SCAN_TIMEFRAME):
            try:
                out[f"{pair} {tf}"] = ingest_pair(pair, tf, outputsize=200)
            except Exception as exc:          # one failing series must not stop the rest
                out[f"{pair} {tf}"] = f"error: {exc}"
    return out
