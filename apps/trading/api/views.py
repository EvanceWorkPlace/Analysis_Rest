from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError as DjangoValidationError
from django.utils.dateparse import parse_time
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.analysis.config import DERIV_PAIRS, TIMEFRAME_MINUTES
from apps.ml_engine.models import ModelVersion
from apps.signals.models import Signal
from ..deriv import DerivAPIError, DerivClient
from ..models import DerivCredential, TradeOrder, TradingAuditEvent
from ..services import (approve_order, audit, connect_credential, execute_order, get_profile,
                        close_position, manage_open_positions, prepare_signal, profile_status)


PROFILE_FIELDS = {
    "mode", "enabled", "account_balance", "max_stake", "risk_percent", "stop_loss_amount",
    "take_profit_amount", "max_daily_loss", "daily_profit_target", "pairs", "timeframe",
    "contract_type", "duration", "duration_unit", "min_confidence", "max_trades_per_hour",
    "max_concurrent_trades", "schedule_start", "schedule_end", "llm_provider", "llm_model", "ml_model_id",
}
MONEY_FIELDS = {"account_balance", "max_stake", "risk_percent", "stop_loss_amount", "take_profit_amount",
                "max_daily_loss", "daily_profit_target", "min_confidence"}


def serialize_profile(profile):
    return {
        "mode": profile.mode, "enabled": profile.enabled, "emergency_stop": profile.emergency_stop,
        "live_trading_authorized": profile.live_trading_authorized,
        "account_balance": str(profile.account_balance), "max_stake": str(profile.max_stake),
        "risk_percent": str(profile.risk_percent), "stop_loss_amount": str(profile.stop_loss_amount),
        "take_profit_amount": str(profile.take_profit_amount), "max_daily_loss": str(profile.max_daily_loss),
        "daily_profit_target": str(profile.daily_profit_target), "pairs": profile.pairs,
        "timeframe": profile.timeframe, "contract_type": profile.contract_type,
        "duration": profile.duration, "duration_unit": profile.duration_unit,
        "min_confidence": str(profile.min_confidence), "max_trades_per_hour": profile.max_trades_per_hour,
        "max_concurrent_trades": profile.max_concurrent_trades,
        "schedule_start": profile.schedule_start.strftime("%H:%M"),
        "schedule_end": profile.schedule_end.strftime("%H:%M"),
        "llm_provider": profile.llm_provider, "llm_model": profile.llm_model,
        "ml_model_id": profile.ml_model_id, "status": profile_status(profile),
    }


def serialize_order(order):
    return {"id": order.pk, "signal_id": order.signal_id, "symbol": order.symbol,
            "direction": order.direction, "contract_type": order.contract_type, "stake": str(order.stake),
            "currency": order.currency, "duration": order.duration, "duration_unit": order.duration_unit,
            "confidence": str(order.confidence) if order.confidence is not None else None,
            "status": order.status, "contract_id": order.contract_id, "entry_price": str(order.entry_price)
            if order.entry_price is not None else None, "exit_price": str(order.exit_price)
            if order.exit_price is not None else None, "profit_loss": str(order.profit_loss)
            if order.profit_loss is not None else None, "error_code": order.error_code,
            "created_at": order.created_at.isoformat(),
            "opened_at": order.opened_at.isoformat() if order.opened_at else None,
            "closed_at": order.closed_at.isoformat() if order.closed_at else None}


def _configured_llms():
    choices = [{"provider": "none", "model": ""}]
    for provider, key, model in (("openai", "OPENAI_API_KEY", "OPENAI_MODEL"),
                                 ("anthropic", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"),
                                 ("google", "GOOGLE_API_KEY", "GOOGLE_MODEL")):
        if getattr(settings, key, ""):
            choices.append({"provider": provider, "model": getattr(settings, model)})
    return choices


class TradingProfileView(APIView):
    def get(self, request):
        profile = get_profile(request.user)
        credential = DerivCredential.objects.filter(user=request.user).first()
        models = ModelVersion.objects.filter(approved=True)
        return Response({"profile": serialize_profile(profile),
                         "credential": {"connected": bool(credential),
                                        "account_id": credential.account_id if credential else "",
                                        "currency": credential.currency if credential else "",
                                        "is_virtual": credential.is_virtual if credential else None},
                         "choices": {"modes": [x[0] for x in profile.MODES],
                                     "pairs": sorted(DERIV_PAIRS),
                                     "timeframes": list(TIMEFRAME_MINUTES),
                                     "contract_types": [x[0] for x in profile.CONTRACT_TYPES],
                                     "duration_units": [x[0] for x in profile.DURATION_UNITS],
                                     "llms": _configured_llms(),
                                     "ml_models": [{"id": model.id, "name": model.name,
                                                    "timeframe": model.timeframe} for model in models]}})

    def patch(self, request):
        profile = get_profile(request.user)
        updates = request.data
        if not isinstance(updates, dict) or set(updates) - PROFILE_FIELDS:
            return Response({"detail": "Unknown or invalid setting."}, status=400)
        try:
            for field, value in updates.items():
                if field in MONEY_FIELDS:
                    value = Decimal(str(value))
                    if not value.is_finite():
                        raise ValueError
                elif field in ("duration", "max_trades_per_hour", "max_concurrent_trades"):
                    number = Decimal(str(value))
                    if isinstance(value, bool) or not number.is_finite() or number != number.to_integral_value():
                        raise ValueError
                    value = int(number)
                elif field in ("enabled",):
                    if not isinstance(value, bool):
                        raise ValueError
                elif field in ("schedule_start", "schedule_end"):
                    value = parse_time(value) if isinstance(value, str) else None
                    if value is None:
                        raise ValueError
                elif field == "pairs":
                    if not isinstance(value, list) or len(value) > len(DERIV_PAIRS) or \
                            any(pair not in DERIV_PAIRS for pair in value) or len(set(value)) != len(value):
                        raise ValueError
                elif field == "ml_model_id":
                    if value in (None, ""):
                        field, value = "ml_model", None
                    else:
                        value = ModelVersion.objects.get(pk=int(value), approved=True)
                        field = "ml_model"
                elif field == "llm_provider":
                    if value not in {row["provider"] for row in _configured_llms()}:
                        raise ValueError
                elif field == "llm_model":
                    provider = updates.get("llm_provider", profile.llm_provider)
                    valid = {row["model"] for row in _configured_llms() if row["provider"] == provider}
                    if value not in valid:
                        raise ValueError
                setattr(profile, field, value)
            if profile.enabled and profile.emergency_stop:
                raise ValueError("clear_emergency_stop_first")
            profile.full_clean(exclude=["user"], validate_unique=False)
        except (ValueError, TypeError, InvalidOperation, ModelVersion.DoesNotExist, DjangoValidationError) as exc:
            detail = str(exc) if str(exc) == "clear_emergency_stop_first" else "Invalid trading settings."
            return Response({"detail": detail}, status=400)
        profile.save()
        audit(request.user, "profile_updated", {"fields": sorted(updates)})
        return Response({"profile": serialize_profile(profile)})


class DerivCredentialView(APIView):
    def post(self, request):
        if not isinstance(request.data, dict):
            return Response({"detail": "Invalid request body."}, status=400)
        token = request.data.get("token")
        if not isinstance(token, str) or not token.strip():
            return Response({"detail": "A Deriv API token is required."}, status=400)
        try:
            account = connect_credential(request.user, token)
        except DerivAPIError as exc:
            return Response({"detail": "Deriv authorization failed.", "code": exc.code}, status=400)
        except ImproperlyConfigured as exc:
            return Response({"detail": str(exc)}, status=503)
        return Response({"connected": True, **account})

    def delete(self, request):
        credential = DerivCredential.objects.filter(user=request.user).first()
        if credential:
            credential.delete()
            profile = get_profile(request.user)
            profile.enabled = False
            profile.emergency_stop = True
            profile.live_trading_authorized = False
            profile.save(update_fields=["enabled", "emergency_stop", "live_trading_authorized", "updated_at"])
            audit(request.user, "credential_removed")
        return Response({"connected": False})


class LiveAuthorizationView(APIView):
    def post(self, request):
        if not isinstance(request.data, dict):
            return Response({"detail": "Invalid request body."}, status=400)
        if request.data.get("confirmation") != "I AUTHORIZE LIVE TRADING":
            return Response({"detail": "Explicit live-trading confirmation is required."}, status=400)
        credential = DerivCredential.objects.filter(user=request.user).first()
        if not credential:
            return Response({"detail": "Connect and verify a Deriv account first."}, status=400)
        try:
            with DerivClient(credential.get_token()) as client:
                account = client.authorize()
        except (DerivAPIError, ImproperlyConfigured) as exc:
            return Response({"detail": "Could not verify the Deriv account.",
                             "code": getattr(exc, "code", "CredentialConfigurationError")}, status=400)
        if bool(account.get("is_virtual", 0)):
            return Response({"detail": "Live authorization requires a verified real account."}, status=400)
        if str(account.get("loginid", "")) != credential.account_id:
            return Response({"detail": "The authorized account does not match the connected account."}, status=400)
        profile = get_profile(request.user)
        profile.live_trading_authorized = True
        profile.save(update_fields=["live_trading_authorized", "updated_at"])
        audit(request.user, "live_trading_authorized", {"account_id": credential.account_id})
        return Response({"live_trading_authorized": True, "enabled": False,
                         "emergency_stop": profile.emergency_stop})


class EmergencyStopView(APIView):
    def post(self, request):
        if not isinstance(request.data, dict):
            return Response({"detail": "Invalid request body."}, status=400)
        profile = get_profile(request.user)
        stop = request.data.get("stop")
        if not isinstance(stop, bool):
            return Response({"detail": "stop must be a boolean."}, status=400)
        if stop:
            profile.emergency_stop = True
            profile.enabled = False
            profile.save(update_fields=["emergency_stop", "enabled", "updated_at"])
            audit(request.user, "emergency_stop_engaged")
            return Response({"enabled": False, "emergency_stop": True})
        credential = DerivCredential.objects.filter(user=request.user).first()
        if profile.mode != "manual" and not credential:
            return Response({"detail": "Connect a Deriv account before resuming."}, status=400)
        live = bool(credential and credential.is_virtual is False)
        if live and not profile.live_trading_authorized:
            return Response({"detail": "Live trading has not been explicitly authorized."}, status=403)
        phrase = "RESUME LIVE TRADING" if live else "RESUME DEMO TRADING"
        if request.data.get("confirmation") != phrase:
            return Response({"detail": "Explicit resume confirmation is required."}, status=400)
        profile.emergency_stop = False
        profile.enabled = True
        profile.save(update_fields=["emergency_stop", "enabled", "updated_at"])
        audit(request.user, "emergency_stop_cleared", {"account_type": "live" if live else "demo"})
        return Response({"enabled": True, "emergency_stop": False})


class RecommendTradeView(APIView):
    def post(self, request):
        if not isinstance(request.data, dict):
            return Response({"detail": "Invalid request body."}, status=400)
        try:
            signal = Signal.objects.get(pk=int(request.data.get("signal_id")))
            order = prepare_signal(request.user, signal)
            if order.status == "queued":
                order = execute_order(order)
        except (ValueError, TypeError, Signal.DoesNotExist) as exc:
            return Response({"detail": str(exc) or "Signal not found."}, status=400)
        return Response({"order": serialize_order(order)}, status=201)


class TradeOrderListView(APIView):
    def get(self, request):
        rows = TradeOrder.objects.filter(user=request.user)[:100]
        return Response({"orders": [serialize_order(order) for order in rows]})


class ApproveTradeView(APIView):
    def post(self, request, pk):
        try:
            order = approve_order(request.user, pk)
        except (TradeOrder.DoesNotExist, ValueError, DerivCredential.DoesNotExist) as exc:
            return Response({"detail": str(exc) or "Trade approval failed."}, status=400)
        return Response({"order": serialize_order(order)})


class RejectTradeView(APIView):
    def post(self, request, pk):
        try:
            order = TradeOrder.objects.get(pk=pk, user=request.user, status="pending_approval")
        except TradeOrder.DoesNotExist:
            return Response({"detail": "Pending trade not found."}, status=404)
        order.status = "rejected"
        order.save(update_fields=["status"])
        audit(request.user, "trade_rejected", {"order_id": order.pk}, order)
        return Response({"order": serialize_order(order)})


class PositionsView(APIView):
    def get(self, request):
        orders = TradeOrder.objects.filter(user=request.user, status="open")
        return Response({"positions": [serialize_order(order) for order in orders]})

    def post(self, request):
        if not isinstance(request.data, dict):
            return Response({"detail": "Invalid request body."}, status=400)
        return Response(manage_open_positions(request.user))


class ClosePositionView(APIView):
    def post(self, request, pk):
        try:
            order = close_position(request.user, pk)
        except (TradeOrder.DoesNotExist, DerivCredential.DoesNotExist) as exc:
            return Response({"detail": str(exc) or "Open position not found."}, status=404)
        except DerivAPIError as exc:
            return Response({"detail": "Position could not be closed.", "code": exc.code}, status=400)
        return Response({"order": serialize_order(order)})


class TradingAuditView(APIView):
    def get(self, request):
        rows = TradingAuditEvent.objects.filter(user=request.user).select_related("order")[:100]
        return Response({"events": [{"event": row.event, "details": row.details,
                                      "order_id": row.order_id, "created_at": row.created_at.isoformat()}
                                     for row in rows]})
