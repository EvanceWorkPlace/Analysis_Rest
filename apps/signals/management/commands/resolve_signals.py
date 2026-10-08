from django.core.management.base import BaseCommand

from apps.signals.services.forward import resolve_pending


class Command(BaseCommand):
    help = "Score stored signals against candles that arrived after them (live forward test)."

    def handle(self, *args, **o):
        self.stdout.write(str(resolve_pending()))
