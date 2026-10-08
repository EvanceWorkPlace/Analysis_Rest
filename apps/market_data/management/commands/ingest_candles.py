from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.analysis.config import TIMEFRAME_MINUTES, context_timeframes
from apps.market_data.providers.twelvedata import ProviderError
from apps.market_data.services.ingest import ingest_pair


class Command(BaseCommand):
    help = "Fetch REAL closed candles from the data provider (needs TWELVE_DATA_API_KEY)."

    def add_arguments(self, parser):
        parser.add_argument("--pairs", help="Comma list; default ACTIVE_PAIRS")
        parser.add_argument("--timeframes", help="Comma list; default scan timeframe plus higher context")
        parser.add_argument("--outputsize", type=int, default=1500)

    def handle(self, *args, **o):
        pairs = [p.strip() for p in (o["pairs"] or ",".join(settings.ACTIVE_PAIRS)).split(",") if p.strip()]
        tfs = [t.strip() for t in o["timeframes"].split(",")] if o["timeframes"] else \
            [settings.SCAN_TIMEFRAME] + context_timeframes(settings.SCAN_TIMEFRAME)
        for tf in tfs:
            if tf not in TIMEFRAME_MINUTES:
                raise CommandError(f"Unknown timeframe {tf}")
        for pair in pairs:
            for tf in tfs:
                try:
                    n = ingest_pair(pair, tf, outputsize=o["outputsize"])
                    self.stdout.write(f"{pair} {tf}: +{n}")
                except ProviderError as exc:
                    self.stderr.write(f"{pair} {tf}: FAILED - {exc}")
