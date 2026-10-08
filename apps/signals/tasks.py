from celery import shared_task
from django.conf import settings

from apps.market_data.tasks import ingest_all
from .services.forward import resolve_pending
from .services.scanner import scan_all


@shared_task
def ingest_and_scan():
    ingest_all()
    res = scan_all(settings.ACTIVE_PAIRS, settings.SCAN_TIMEFRAME)
    return {"scanned": len(res["signals"]), "errors": res["errors"]}


@shared_task
def resolve_signals_task():
    return resolve_pending()
