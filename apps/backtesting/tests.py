from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.market_data.services.repository import save_candles
from apps.signals.tests import load_fixture
from .models import BacktestRun
from .services.runner import run_and_store


class BacktestTests(TestCase):
    def setUp(self):
        load_fixture()
        self.user = get_user_model().objects.create_user("analyst", password="s3cure-passw0rd!")

    def test_run_persists_metrics_and_trades(self):
        run = run_and_store("USD/ZAR", "15m")
        self.assertGreater(run.metrics["trades"], 0)
        self.assertEqual(run.trades.count(), run.metrics["trades"])
        for t in run.trades.all()[:50]:
            self.assertGreater(t.entry_time, t.signal_time)

    def test_api_validates_and_requires_login(self):
        c = APIClient()
        self.assertIn(c.post("/api/backtests/", {}, format="json").status_code, (401, 403))
        c.force_authenticate(self.user)
        self.assertEqual(c.post("/api/backtests/", {"pair": "USD/ZAR", "timeframe": "15m", "entry_threshold": 5}, format="json").status_code, 400)
        self.assertEqual(c.post("/api/backtests/", {"pair": "EUR/USD", "timeframe": "15m"}, format="json").status_code, 422)  # no data
        r = c.post("/api/backtests/", {"pair": "USD/ZAR", "timeframe": "15m"}, format="json")
        self.assertEqual(r.status_code, 201)
        d = c.get(f"/api/backtests/{r.json()['id']}/").json()
        self.assertIn("assumptions", d)
