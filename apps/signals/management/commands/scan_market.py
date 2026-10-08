from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.analysis.config import FOREX_PAIRS, TIMEFRAME_MINUTES
from apps.signals.services.scanner import scan_all


class Command(BaseCommand):
    help = "Analyse the latest closed candle of each pair and store ranked signals."

    def add_arguments(self, parser):
        parser.add_argument("--pairs")
        parser.add_argument("--timeframe", default=settings.SCAN_TIMEFRAME)

    def handle(self, *args, **o):
        pairs = [p.strip() for p in (o["pairs"] or ",".join(settings.ACTIVE_PAIRS)).split(",") if p.strip()]
        bad = [p for p in pairs if p not in FOREX_PAIRS]
        if bad or o["timeframe"] not in TIMEFRAME_MINUTES:
            raise CommandError(f"Unknown pair/timeframe: {bad or o['timeframe']}")
        out = scan_all(pairs, o["timeframe"])
        for s in sorted(out["signals"], key=lambda x: -x.opportunity_score):
            self.stdout.write(f"{s.pair:8} {s.direction:4} score={s.rule_score:5.1f} opp={s.opportunity_score:5.1f} {s.gate}")
        for p, e in out["errors"].items():
            self.stderr.write(f"{p}: {e}")
