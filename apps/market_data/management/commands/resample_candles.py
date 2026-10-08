from django.core.management.base import BaseCommand, CommandError

from apps.analysis.config import FOREX_PAIRS, TIMEFRAME_MINUTES
from apps.analysis.features import resample_ohlc
from apps.market_data.services.repository import load_candles, save_candles


class Command(BaseCommand):
    help = "Build higher timeframes from stored finer candles (complete buckets only)."

    def add_arguments(self, parser):
        parser.add_argument("--pair", required=True)
        parser.add_argument("--source", required=True, help="e.g. 15m")
        parser.add_argument("--targets", required=True, help="e.g. 1h,4h,1d")

    def handle(self, *args, **o):
        if o["pair"] not in FOREX_PAIRS:
            raise CommandError("Unknown pair")
        src = load_candles(o["pair"], o["source"])
        if src.empty:
            raise CommandError("No source candles stored")
        for tf in o["targets"].split(","):
            tf = tf.strip()
            if tf not in TIMEFRAME_MINUTES or TIMEFRAME_MINUTES[tf] <= TIMEFRAME_MINUTES[o["source"]]:
                raise CommandError(f"Target {tf} must be a higher timeframe than {o['source']}")
            n = save_candles(o["pair"], tf, resample_ohlc(src, tf), source=f"resampled:{o['source']}")
            self.stdout.write(f"{o['pair']} {tf}: +{n}")
