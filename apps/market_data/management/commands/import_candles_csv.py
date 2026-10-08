from django.core.management.base import BaseCommand, CommandError

from apps.analysis.config import FOREX_PAIRS, TIMEFRAME_MINUTES
from apps.market_data.services.csv_import import import_csv


class Command(BaseCommand):
    help = "Import real historical candles from a CSV (columns: time, open, high, low, close[, volume])."

    def add_arguments(self, parser):
        parser.add_argument("file")
        parser.add_argument("--pair", required=True)
        parser.add_argument("--timeframe", required=True)
        parser.add_argument("--tz", default="UTC", help="Timezone of the CSV timestamps (default UTC)")

    def handle(self, *args, **o):
        if o["pair"] not in FOREX_PAIRS:
            raise CommandError(f"Unknown pair {o['pair']}")
        if o["timeframe"] not in TIMEFRAME_MINUTES:
            raise CommandError(f"Unknown timeframe {o['timeframe']}")
        try:
            n = import_csv(o["file"], o["pair"], o["timeframe"], o["tz"])
        except (ValueError, OSError) as exc:
            raise CommandError(str(exc))
        self.stdout.write(self.style.SUCCESS(f"Imported {n} new candles."))
