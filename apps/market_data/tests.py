import io
import tempfile

import pandas as pd
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.analysis.tests.helpers import synthetic_candles          # synthetic fixtures: tests only
from .models import Candle
from .providers.twelvedata import ProviderError, TwelveDataProvider
from .services.csv_import import read_csv
from .services.repository import load_candles, save_candles


class ProviderParseTests(TestCase):
    def payload(self):
        return {"status": "ok", "values": [
            {"datetime": "2025-01-06 10:15:00", "open": "18.1", "high": "18.2", "low": "18.0", "close": "18.15", "volume": "0"},
            {"datetime": "2025-01-06 10:00:00", "open": "18.0", "high": "18.15", "low": "17.95", "close": "18.1", "volume": "0"}]}

    def test_sorted_utc_and_forming_bar_dropped(self):
        now = pd.Timestamp("2025-01-06 10:20:00", tz="UTC")           # 10:15 bar closes at 10:30 -> still forming
        df = TwelveDataProvider.parse(self.payload(), "15m", now=now)
        self.assertEqual(len(df), 1)
        self.assertEqual(str(df.index[0]), "2025-01-06 10:00:00+00:00")

    def test_provider_error_is_raised_not_swallowed(self):
        with self.assertRaises(ProviderError):
            TwelveDataProvider.parse({"status": "error", "message": "bad key"}, "15m")


class RepositoryTests(TestCase):
    def test_save_is_idempotent_and_roundtrips(self):
        df = synthetic_candles(n=600, seed=1)
        n1 = save_candles("USD/ZAR", "15m", df, "test")
        n2 = save_candles("USD/ZAR", "15m", df, "test")
        self.assertGreater(n1, 0); self.assertEqual(n2, 0)
        back = load_candles("USD/ZAR", "15m")
        self.assertEqual(len(back), n1)
        self.assertTrue(((back["close"] - df["close"].loc[back.index]).abs() < 1e-7).all())

    def test_csv_import_localises_to_utc(self):
        csv = "time,open,high,low,close\n2025-01-06 12:00,18.0,18.2,17.9,18.1\n2025-01-06 12:15,18.1,18.3,18.0,18.2\n"
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as fh:
            fh.write(csv)
        df = read_csv(fh.name, tz="Africa/Johannesburg")
        self.assertEqual(str(df.index[0]), "2025-01-06 10:00:00+00:00")   # 12:00 SAST = 10:00 UTC


class MarketApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = get_user_model().objects.create_user("analyst", password="s3cure-passw0rd!")

    def test_requires_login(self):
        self.assertIn(self.client.get("/api/market-data/pairs/").status_code, (401, 403))

    def test_rejects_unknown_pair_and_timeframe(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get("/api/market-data/candles/?pair=XXX/YYY&timeframe=15m").status_code, 400)
        self.assertEqual(self.client.get("/api/market-data/candles/?pair=USD/ZAR&timeframe=7m").status_code, 400)

    def test_candles_empty_without_data_never_invented(self):
        self.client.force_authenticate(self.user)
        r = self.client.get("/api/market-data/candles/?pair=USD/ZAR&timeframe=15m")
        self.assertEqual(r.status_code, 200); self.assertEqual(r.json()["count"], 0)
