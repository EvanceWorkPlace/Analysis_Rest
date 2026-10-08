import json

from django.core.management.base import BaseCommand, CommandError

from apps.analysis.config import FOREX_PAIRS, TIMEFRAME_MINUTES
from apps.market_data.services.pipeline import InsufficientData
from apps.backtesting.services.runner import run_and_store


class Command(BaseCommand):
    help = "Run and store a backtest on stored candles."

    def add_arguments(self, parser):
        parser.add_argument("--pair", required=True)
        parser.add_argument("--timeframe", required=True)
        parser.add_argument("--spread-pips", type=float)

    def handle(self, *args, **o):
        if o["pair"] not in FOREX_PAIRS or o["timeframe"] not in TIMEFRAME_MINUTES:
            raise CommandError("Unknown pair or timeframe")
        try:
            run = run_and_store(o["pair"], o["timeframe"], spread_pips=o["spread_pips"])
        except InsufficientData as exc:
            raise CommandError(str(exc))
        self.stdout.write(json.dumps(run.metrics, indent=2, default=str))
