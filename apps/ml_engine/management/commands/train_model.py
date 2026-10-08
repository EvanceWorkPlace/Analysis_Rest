import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.analysis.config import TIMEFRAME_MINUTES
from apps.ml_engine.services.trainer import train_model


class Command(BaseCommand):
    help = "Train + evaluate the setup-filter model on stored real candles. Approval requires out-of-sample proof."

    def add_arguments(self, parser):
        parser.add_argument("--pairs", help="Comma list; default ACTIVE_PAIRS")
        parser.add_argument("--timeframe", default=settings.SCAN_TIMEFRAME)

    def handle(self, *args, **o):
        if o["timeframe"] not in TIMEFRAME_MINUTES:
            raise CommandError("Unknown timeframe")
        pairs = [p.strip() for p in (o["pairs"] or ",".join(settings.ACTIVE_PAIRS)).split(",") if p.strip()]
        mv = train_model(pairs, o["timeframe"])
        self.stdout.write(json.dumps(mv.report, indent=2, default=str))
        self.stdout.write(self.style.SUCCESS(f"Model {mv.name}: approved={mv.approved} active={mv.active}")
                          if mv.approved else self.style.WARNING(f"Model {mv.name} NOT approved - not used for scoring."))
