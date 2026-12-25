import pandas as pd
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from unittest.mock import patch

from apps.analysis.features import resample_ohlc, clean_candles
from apps.analysis.tests.helpers import synthetic_candles          # synthetic fixtures: tests only
from apps.market_data.services.repository import load_candles, save_candles
from .models import Signal
from .services.scanner import scan_pair, scan_all
from .services.forward import resolve_pending


def load_fixture():
    base = clean_candles(synthetic_candles(n=9000, seed=3))
    save_candles("USD/ZAR", "15m", base, "test")
    for tf in ("1h", "4h", "1d"):
        save_candles("USD/ZAR", tf, resample_ohlc(base, tf), "test")
    return base


@override_settings(STALE_AFTER_BARS=10**9)          # fixture data is historical, not live
class ScannerTests(TestCase):
    def setUp(self):
        self.base = load_fixture()

    def test_scan_is_idempotent_per_bar(self):
        a = scan_pair("USD/ZAR", "15m")
        b = scan_pair("USD/ZAR", "15m")
        self.assertEqual(a.id, b.id)
        self.assertEqual(Signal.objects.count(), 1)

    def test_signal_uses_last_closed_bar_only(self):
        s = scan_pair("USD/ZAR", "15m")
        self.assertEqual(s.bar_open_time, self.base.index[-1].to_pydatetime())

    def test_trade_levels_and_no_invented_confidence(self):
        s = scan_pair("USD/ZAR", "15m")
        if s.direction != "WAIT":
            self.assertEqual(s.confidence_basis, "confluence_score_uncalibrated")   # no approved ML model exists
            self.assertIsNone(s.ml_probability)
            self.assertIsNone(s.expected_minutes)                                   # no measured history yet
        else:
            self.assertIsNone(s.entry)

    def test_missing_data_reports_error_not_fake_signal(self):
        out = scan_all(["EUR/USD"], "15m")
        self.assertEqual(out["signals"], []); self.assertIn("EUR/USD", out["errors"])

    @override_settings(STALE_AFTER_BARS=3)
    def test_stale_data_forces_wait(self):
        s = scan_pair("USD/ZAR", "15m")
        self.assertEqual(s.direction, "WAIT"); self.assertIn(s.gate, ("stale_data", "market_closed"))

    def test_forward_resolution_never_uses_unavailable_future(self):
        s = scan_pair("USD/ZAR", "15m")
        s.outcome = "PENDING"; s.save()
        res = resolve_pending()
        s.refresh_from_db()
        self.assertEqual(s.outcome, "PENDING")           # last bar has no later candles to judge it


@override_settings(STALE_AFTER_BARS=10**9)
class SignalApiTests(TestCase):
    def setUp(self):
        cache.clear()
        load_fixture()
        self.client = APIClient()
        self.user = get_user_model().objects.create_user("analyst", password="s3cure-passw0rd!")

    def test_all_endpoints_require_login(self):
        for url in ("/api/signals/opportunities/", "/api/signals/status/", "/api/signals/chart/?pair=USD/ZAR"):
            self.assertIn(self.client.get(url).status_code, (401, 403), url)
        self.assertIn(self.client.post("/api/signals/scan/", {}, format="json").status_code, (401, 403))

    def test_status_reports_data_quality_for_active_pairs(self):
        self.client.force_authenticate(self.user)
        with self.settings(ACTIVE_PAIRS=["USD/ZAR"], SCAN_TIMEFRAME="1h"):
            response = self.client.get("/api/signals/status/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"][0]["pair"], "USD/ZAR")
        self.assertGreater(response.json()["data"][0]["count"], 0)
        self.assertIn("market_data", response.json())
        self.assertIn("deriv_configured", response.json()["market_data"])

    def test_scan_then_rank_then_chart_then_explanation(self):
        self.client.force_authenticate(self.user)
        with self.settings(ACTIVE_PAIRS=["USD/ZAR"]):
            with patch("apps.signals.api.views.ingest_pair", return_value=0):
                r = self.client.post("/api/signals/scan/", {"timeframe": "15m", "pairs": ["USD/ZAR"]}, format="json")
            self.assertEqual(r.status_code, 200); self.assertEqual(r.json()["scanned"], 1)
            opp = self.client.get("/api/signals/opportunities/?timeframe=15m").json()["opportunities"]
            self.assertEqual(len(opp), 1)
            chart = self.client.get("/api/signals/chart/?pair=USD/ZAR&timeframe=15m&limit=100").json()
            self.assertEqual(len(chart["candles"]), 100); self.assertIn("ema200", chart["overlays"])
            ex = self.client.get(f"/api/ai/signals/{opp[0]['id']}/explanation/").json()
            self.assertEqual(ex["source"], "template"); self.assertIn("summary", ex["explanation"])

    def test_scan_rejects_bad_input(self):
        self.client.force_authenticate(self.user)
        with patch("apps.signals.api.views.HeavyThrottle.allow_request", return_value=True):
            self.assertEqual(self.client.post("/api/signals/scan/", {"pairs": ["NOPE/NOPE"]}, format="json").status_code, 400)
            self.assertEqual(self.client.post("/api/signals/scan/", {"timeframe": "9m"}, format="json").status_code, 400)

    def test_scan_ingests_a_pair_without_stored_candles(self):
        self.client.force_authenticate(self.user)
        source = load_candles("USD/ZAR", "15m")

        def save_as_pair(pair, timeframe, outputsize):
            save_candles(pair, timeframe, source, "test")

        with patch("apps.signals.api.views.ingest_pair", side_effect=save_as_pair) as ingest:
            response = self.client.post("/api/signals/scan/", {
                "timeframe": "15m", "pairs": ["XAU/USD"]}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["scanned"], 1)
        ingest.assert_called_once_with("XAU/USD", "15m", outputsize=500)

    def test_scan_refreshes_candles_even_when_history_is_sufficient(self):
        self.client.force_authenticate(self.user)
        cache_key = "price-refresh:USD/ZAR:15m"
        cache.delete(cache_key)
        try:
            with patch("apps.signals.api.views.ingest_pair", return_value=0) as ingest:
                response = self.client.post("/api/signals/scan/", {
                    "timeframe": "15m", "pairs": ["USD/ZAR"]}, format="json")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["scanned"], 1)
            ingest.assert_called_once_with("USD/ZAR", "15m", outputsize=500)
        finally:
            cache.delete(cache_key)

    @override_settings(DERIV_APP_ID="")
    def test_deriv_scan_without_app_id_returns_actionable_pair_error(self):
        self.client.force_authenticate(self.user)
        cache_key = "price-refresh:R_75:15m"
        cache.delete(cache_key)
        try:
            response = self.client.post("/api/signals/scan/", {
                "timeframe": "15m", "pairs": ["R_75"]}, format="json")
        finally:
            cache.delete(cache_key)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["scanned"], 0)
        self.assertEqual(response.json()["errors"]["R_75"], "DERIV_APP_ID is not set.")
