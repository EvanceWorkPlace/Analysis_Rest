import json
import io
import tempfile
from unittest import mock

import pandas as pd
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.analysis.tests.helpers import synthetic_candles          # synthetic fixtures: tests only
from .models import Candle
from .providers.deriv import DerivProvider
from .providers.twelvedata import ProviderError, TwelveDataProvider, get_provider
from .services.csv_import import read_csv
from .services.pipeline import InsufficientData, build_evaluated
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

    def test_missing_volume_defaults_to_zero(self):
        payload = {"status": "ok", "values": [
            {"datetime": "2025-01-06 09:00:00", "open": "18.0", "high": "18.2", "low": "17.9", "close": "18.1"}]}
        df = TwelveDataProvider.parse(payload, "15m", now=pd.Timestamp("2025-01-06 10:00:00", tz="UTC"))
        self.assertEqual(df["volume"].tolist(), [0])

    @mock.patch("apps.market_data.providers.twelvedata.requests.get")
    def test_http_error_does_not_expose_api_key(self, get):
        import requests

        response = requests.Response()
        response.status_code = 404
        response.url = "https://provider.invalid/data?apikey=hidden-secret"
        get.return_value = response
        provider = TwelveDataProvider(api_key="hidden-secret")
        with self.assertRaises(ProviderError) as error:
            provider.fetch("XAG/USD", "1h", outputsize=2)
        self.assertNotIn("hidden-secret", str(error.exception))
        self.assertIn("HTTP 404", str(error.exception))


class DerivProviderTests(TestCase):
    @mock.patch("apps.market_data.providers.deriv.websocket.create_connection")
    def test_invalid_app_id_is_rejected_before_network_use(self, connect):
        with self.assertRaisesRegex(ProviderError, "App ID shown in Deriv's developer dashboard"):
            DerivProvider(app_id="invalid app id")
        connect.assert_not_called()

    @override_settings(DERIV_APP_ID="12345")
    def test_deriv_symbols_use_their_own_provider(self):
        self.assertIsInstance(get_provider("R_75"), DerivProvider)
        self.assertIsInstance(get_provider("R_25"), DerivProvider)
        self.assertIsInstance(get_provider("1HZ100V"), DerivProvider)
        self.assertIsInstance(get_provider("EUR/USD"), TwelveDataProvider)

    @override_settings(DERIV_APP_ID=" 12345 ")
    def test_deriv_app_id_is_trimmed(self):
        self.assertEqual(DerivProvider().app_id, "12345")

    def test_deriv_app_id_accepts_dashboard_alphanumeric_format(self):
        self.assertEqual(DerivProvider(app_id="AbC123_x-9").app_id, "AbC123_x-9")

    def test_parse_converts_epoch_and_drops_forming_candle(self):
        rows = [
            {"epoch": 1760000000, "open": "100", "high": "102", "low": "99", "close": "101"},
            {"epoch": 1760000300, "open": "101", "high": "103", "low": "100", "close": "102"},
        ]
        now = pd.to_datetime(1760000599, unit="s", utc=True)
        frame = DerivProvider.parse({"candles": rows}, "5m", now=now)
        self.assertEqual(len(frame), 1)
        self.assertEqual(str(frame.index.tz), "UTC")
        self.assertEqual(frame["volume"].iloc[0], 0)

    @mock.patch("apps.market_data.providers.deriv.websocket.create_connection")
    def test_fetch_requests_selected_symbol_and_granularity(self, connect):
        class FakeSocket:
            def __init__(self):
                self.requests = []

            def send(self, message):
                self.requests.append(json.loads(message))

            def recv(self):
                request = self.requests[-1]
                if "authorize" in request:
                    return json.dumps({"req_id": request["req_id"], "authorize": {"loginid": "VRTC123"}})
                return json.dumps({"req_id": request["req_id"], "candles": [
                    {"epoch": 1760000000, "open": "100", "high": "102", "low": "99", "close": "101"}]})

            def close(self):
                return None

        socket = FakeSocket()
        connect.return_value = socket
        provider = DerivProvider(app_id="AbC123_x-9", timeout=9)
        provider.fetch("R_75", "15m", outputsize=7000)
        self.assertEqual(connect.call_args.args[0], "wss://ws.derivws.com/websockets/v3?app_id=AbC123_x-9")
        self.assertEqual(connect.call_args.kwargs["timeout"], 9)
        self.assertEqual(socket.requests[-1]["ticks_history"], "R_75")
        self.assertEqual(socket.requests[-1]["granularity"], 900)
        self.assertEqual(socket.requests[-1]["count"], 5000)

    @override_settings(DERIV_APP_ID="12345", DERIV_API_KEY="catalog-test-token")
    @mock.patch("apps.market_data.providers.deriv.websocket.create_connection")
    def test_active_symbol_catalog_uses_server_token_and_returns_market_metadata(self, connect):
        class FakeSocket:
            def __init__(self):
                self.requests = []

            def send(self, message):
                self.requests.append(json.loads(message))

            def recv(self):
                request = self.requests[-1]
                if "authorize" in request:
                    return json.dumps({"req_id": request["req_id"], "authorize": {"loginid": "VRTC123"}})
                return json.dumps({"req_id": request["req_id"], "active_symbols": [{
                    "symbol": "R_20", "display_name": "Volatility 20 Index",
                    "market_display_name": "Derived", "submarket_display_name": "Volatility Indices",
                }]})

            def close(self):
                return None

        socket = FakeSocket()
        connect.return_value = socket
        symbols = DerivProvider().fetch_symbols()
        self.assertEqual(symbols[0]["symbol"], "R_20")
        self.assertEqual(socket.requests[0]["authorize"], "catalog-test-token")
        self.assertEqual(socket.requests[1]["active_symbols"], "brief")

    @mock.patch("apps.market_data.providers.deriv.websocket.create_connection")
    def test_handshake_error_reports_status_without_app_id(self, connect):
        error = RuntimeError("rejected")
        error.status_code = 403
        connect.side_effect = error
        provider = DerivProvider(app_id="12345", timeout=1)
        with self.assertRaises(ProviderError) as raised:
            provider.fetch("R_75", "1h", outputsize=1)
        self.assertIn("HTTP 403", str(raised.exception))
        self.assertNotIn("12345", str(raised.exception))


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

    @override_settings(DERIV_APP_ID="invalid app id")
    def test_missing_rdbull_history_reports_deriv_app_id_setup(self):
        with self.assertRaises(InsufficientData) as raised:
            build_evaluated("RDBULL", "1h")
        self.assertIn("App ID shown in Deriv's developer dashboard", str(raised.exception))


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

    @override_settings(DERIV_APP_ID="", DERIV_API_KEY="")
    def test_gold_and_silver_are_supported_with_explicit_price_steps(self):
        self.client.force_authenticate(self.user)
        response = self.client.get("/api/market-data/pairs/")
        data = response.json()
        pairs = data["pairs"]
        steps = {item["pair"]: item["pip_size"] for item in pairs}
        self.assertEqual(steps["XAU/USD"], 0.01)
        self.assertEqual(steps["XAG/USD"], 0.001)
        self.assertEqual(steps["R_10"], 1.0)
        self.assertEqual(steps["1HZ100V"], 1.0)
        self.assertIn("USTEC", steps)
        self.assertIn("VIX", steps)
        self.assertIn("Volatility indices", {market["name"] for market in data["markets"]})
        self.assertIn("Boom & Crash", {market["name"] for market in data["markets"]})
        self.assertEqual(data["catalog_source"], "static")

    def test_candles_empty_without_data_never_invented(self):
        self.client.force_authenticate(self.user)
        r = self.client.get("/api/market-data/candles/?pair=USD/ZAR&timeframe=15m")
        self.assertEqual(r.status_code, 200); self.assertEqual(r.json()["count"], 0)

    @override_settings(DERIV_APP_ID="12345", DERIV_API_KEY="")
    @mock.patch("apps.market_data.providers.deriv.DerivProvider.fetch_symbols", return_value=[{
        "symbol": "R_20", "display_name": "Volatility 20 Index",
        "market_display_name": "Derived", "submarket_display_name": "Volatility Indices",
    }])
    def test_live_catalogue_keeps_static_vix_and_exposes_dynamic_symbols(self, fetch_symbols):
        from apps.market_data.services.catalog import CATALOG_CACHE_KEY, SYMBOL_CACHE_KEY

        cache.delete(CATALOG_CACHE_KEY)
        cache.delete(SYMBOL_CACHE_KEY)
        self.client.force_authenticate(self.user)
        response = self.client.get("/api/market-data/pairs/")
        data = response.json()
        symbols = {row["pair"] for row in data["pairs"]}
        self.assertIn("VIX", symbols)
        self.assertIn("R_20", symbols)
        self.assertEqual(data["catalog_source"], "deriv")
        self.assertEqual(response.status_code, 200)
        cache.delete(CATALOG_CACHE_KEY)
        cache.delete(SYMBOL_CACHE_KEY)
