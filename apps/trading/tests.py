from decimal import Decimal
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.signals.models import Signal
from apps.ml_engine.models import ModelVersion
from .deriv import DerivClient
from .models import DerivCredential, TradeOrder, TradingAuditEvent, TradingProfile
from .services import execute_order, manage_open_positions, prepare_signal


TEST_ENCRYPTION_KEY = Fernet.generate_key().decode("ascii")


@override_settings(DERIV_TOKEN_ENCRYPTION_KEY=TEST_ENCRYPTION_KEY)
class TradingTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("trader", password="long-password-123")
        self.other_user = get_user_model().objects.create_user("other", password="long-password-456")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        now = timezone.now()
        self.signal = Signal.objects.create(
            pair="R_75", timeframe="15m", bar_open_time=now, bar_close_time=now,
            direction="BUY", confidence=92, confidence_basis="confluence_score_uncalibrated",
            rule_score=92, evidence={"ml": {"available": False}, "data_age_bars": 0},
        )
        self.profile = TradingProfile.objects.create(
            user=self.user, pairs=["R_75"], account_balance=Decimal("1000"),
            max_stake=Decimal("100"), risk_percent=Decimal("1"), min_confidence=Decimal("80"),
        )

    @override_settings(DERIV_APP_ID="AbC123_x-9")
    @patch("apps.trading.deriv.websocket.create_connection")
    def test_deriv_client_accepts_dashboard_app_id(self, connect):
        client = DerivClient()
        with client:
            pass
        self.assertEqual(connect.call_args.args[0], "wss://ws.derivws.com/websockets/v3?app_id=AbC123_x-9")

    def test_profile_is_safe_by_default_and_user_scoped(self):
        self.assertEqual(self.profile.mode, "manual")
        self.assertFalse(self.profile.enabled)
        self.assertTrue(self.profile.emergency_stop)
        response = self.client.get("/api/trading/profile/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["profile"]["emergency_stop"])
        self.assertNotIn("token", str(response.json()).lower())
        self.assertEqual(TradingProfile.objects.filter(user=self.other_user).count(), 0)

    def test_token_is_encrypted_and_never_returned(self):
        credential = DerivCredential(user=self.user, encrypted_token="")
        credential.set_token("secret-deriv-token")
        encrypted = credential.encrypted_token
        self.assertNotIn("secret-deriv-token", encrypted)
        credential.save()
        self.assertEqual(DerivCredential.objects.get(user=self.user).get_token(), "secret-deriv-token")

    def test_manual_recommendation_is_idempotent_and_does_not_execute(self):
        first = prepare_signal(self.user, self.signal)
        second = prepare_signal(self.user, self.signal)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.status, "recommended")
        self.assertEqual(TradeOrder.objects.filter(user=self.user).count(), 1)
        self.assertFalse(first.contract_id)
        self.assertTrue(TradingAuditEvent.objects.filter(event="trade_recommended", order=first).exists())

    def test_semi_automatic_signal_waits_for_approval(self):
        self.profile.mode = "semi_auto"
        self.profile.save(update_fields=["mode"])
        order = prepare_signal(self.user, self.signal)
        self.assertEqual(order.status, "pending_approval")

    @patch("apps.trading.services.score_setup", return_value={"available": True, "probability": 0.91})
    @patch("apps.trading.services.analyse")
    def test_selected_approved_model_gates_trade_confidence(self, analyse, score_setup):
        model = ModelVersion.objects.create(name="selected-approved", timeframe="15m", approved=True,
                                            active=False, file_name="selected.joblib", sha256="a" * 64)
        self.profile.ml_model = model
        self.profile.min_confidence = Decimal("90")
        self.profile.save(update_fields=["ml_model", "min_confidence"])
        analyse.return_value = ([], {"bar_open_time": self.signal.bar_open_time.isoformat()}, None, None, None)
        order = prepare_signal(self.user, self.signal)
        self.assertEqual(order.status, "recommended")
        self.assertEqual(order.confidence, Decimal("91.00"))
        score_setup.assert_called_once()

    def test_stale_signal_is_not_prepared_for_trading(self):
        self.signal.evidence = {"data_age_bars": 999}
        self.signal.save(update_fields=["evidence"])
        with self.assertRaisesMessage(ValueError, "stale_signal"):
            prepare_signal(self.user, self.signal)

    def test_automatic_mode_respects_emergency_stop(self):
        self.profile.mode = "automatic"
        self.profile.enabled = True
        self.profile.save(update_fields=["mode", "enabled"])
        with self.assertRaisesMessage(ValueError, "automatic_trading_stopped"):
            prepare_signal(self.user, self.signal)

    def test_real_account_requires_explicit_live_authorization(self):
        self.profile.mode = "automatic"
        self.profile.enabled = True
        self.profile.emergency_stop = False
        self.profile.save(update_fields=["mode", "enabled", "emergency_stop"])
        DerivCredential.objects.create(user=self.user, encrypted_token="", is_virtual=False)
        with self.assertRaisesMessage(ValueError, "live_trading_not_authorized"):
            prepare_signal(self.user, self.signal)

    @patch("apps.trading.services.DerivClient")
    def test_execution_uses_proposal_then_records_open_contract(self, client_class):
        self.profile.mode = "automatic"
        self.profile.enabled = True
        self.profile.emergency_stop = False
        self.profile.save(update_fields=["mode", "enabled", "emergency_stop"])
        credential = DerivCredential(user=self.user, encrypted_token="", account_id="VRTC123", is_virtual=True)
        credential.set_token("demo-token")
        credential.save()
        order = prepare_signal(self.user, self.signal)
        client = client_class.return_value.__enter__.return_value
        client.authorize.return_value = {"loginid": "VRTC123", "is_virtual": 1}
        client.proposal.return_value = {"id": "proposal-1", "ask_price": "10"}
        client.buy.return_value = {"contract_id": 987, "buy_price": "10"}
        executed = execute_order(order)
        self.assertEqual(executed.status, "open")
        self.assertEqual(executed.contract_id, "987")
        client.proposal.assert_called_once()
        client.buy.assert_called_once_with("proposal-1", float(order.stake))

    @patch("apps.trading.services.DerivClient")
    def test_position_monitor_sells_at_configured_stop_loss(self, client_class):
        credential = DerivCredential(user=self.user, encrypted_token="", account_id="VRTC123", is_virtual=True)
        credential.set_token("demo-token")
        credential.save()
        order = TradeOrder.objects.create(
            user=self.user, signal=self.signal, idempotency_key="open-1", contract_id="987",
            symbol="R_75", direction="BUY", contract_type="CALL", stake=Decimal("100"),
            duration=5, duration_unit="m", status="open", stop_loss_amount=Decimal("10"),
        )
        client = client_class.return_value.__enter__.return_value
        client.authorize.return_value = {"loginid": "VRTC123", "is_virtual": 1}
        client.open_contract.return_value = {"profit": "-15", "is_sold": 0, "is_expired": 0}
        client.sell.return_value = {"sold_for": "85"}
        result = manage_open_positions(self.user)
        order.refresh_from_db()
        self.assertEqual(result["closed"], 1)
        self.assertEqual(order.status, "closed")
        self.assertEqual(order.profit_loss, Decimal("-15"))
        client.sell.assert_called_once_with("987")

    @patch("apps.trading.services.DerivClient")
    def test_daily_loss_limit_stops_and_closes_open_contracts(self, client_class):
        self.profile.enabled = True
        self.profile.emergency_stop = False
        self.profile.max_daily_loss = Decimal("10")
        self.profile.save(update_fields=["enabled", "emergency_stop", "max_daily_loss"])
        credential = DerivCredential(user=self.user, encrypted_token="", account_id="VRTC123", is_virtual=True)
        credential.set_token("demo-token")
        credential.save()
        order = TradeOrder.objects.create(
            user=self.user, signal=self.signal, idempotency_key="daily-limit-open", contract_id="988",
            symbol="R_75", direction="BUY", contract_type="CALL", stake=Decimal("100"),
            duration=5, duration_unit="m", status="open",
        )
        client = client_class.return_value.__enter__.return_value
        client.authorize.return_value = {"loginid": "VRTC123", "is_virtual": 1}
        client.open_contract.return_value = {"profit": "-15", "is_sold": 0, "is_expired": 0}
        client.sell.return_value = {"sold_for": "85"}
        manage_open_positions(self.user)
        order.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertTrue(self.profile.emergency_stop)
        self.assertFalse(self.profile.enabled)
        self.assertEqual(order.status, "closed")
        self.assertTrue(TradingAuditEvent.objects.filter(event="maximum_daily_loss_reached").exists())

    def test_api_rejects_unlisted_markets_and_live_resume_without_confirmation(self):
        response = self.client.patch("/api/trading/profile/", {"pairs": ["EUR/USD"]}, format="json")
        self.assertEqual(response.status_code, 400)
        response = self.client.patch("/api/trading/profile/", {
            "duration": "10", "max_trades_per_hour": "3", "max_concurrent_trades": "2",
            "risk_percent": "1.5", "pairs": ["R_75"],
        }, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["profile"]["duration"], 10)
        response = self.client.post("/api/trading/emergency-stop/", {
            "stop": False, "confirmation": "RESUME LIVE TRADING"}, format="json")
        self.assertEqual(response.status_code, 400)

    @patch("apps.trading.services.DerivClient")
    def test_credential_api_authorizes_and_never_echoes_token(self, client_class):
        client = client_class.return_value.__enter__.return_value
        client.authorize.return_value = {"scopes": ["trade"], "loginid": "VRTC123", "currency": "USD", "is_virtual": 1}
        response = self.client.post("/api/trading/credential/", {"token": "secret-deriv-token"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("secret-deriv-token", str(response.json()))
        self.assertEqual(DerivCredential.objects.get(user=self.user).get_token(), "secret-deriv-token")
