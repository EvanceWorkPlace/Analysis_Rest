"""Risk-gated orchestration between stored signals and Deriv contracts."""
from decimal import Decimal, InvalidOperation
import logging

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone
import pandas as pd

from apps.analysis.config import DERIV_PAIRS, TIMEFRAME_MINUTES
from apps.market_data.services.ingest import ingest_pair
from apps.signals.models import Signal
from apps.signals.services.scanner import analyse, scan_pair
from apps.ml_engine.services.registry import score_setup
from .deriv import DerivAPIError, DerivClient
from .models import DerivCredential, TradeOrder, TradingAuditEvent, TradingProfile

log = logging.getLogger(__name__)


def audit(user, event: str, details: dict | None = None, order=None):
    TradingAuditEvent.objects.create(user=user, order=order, event=event, details=details or {})


def get_profile(user):
    return TradingProfile.objects.get_or_create(user=user)[0]


def connect_credential(user, token: str) -> dict:
    """Authorize without logging or returning the supplied token; persist only ciphertext."""
    credential = DerivCredential.objects.filter(user=user).first() or DerivCredential(user=user)
    credential.set_token(token)
    with DerivClient(token) as client:
        account = client.authorize()
    scopes = account.get("scopes", [])
    if "trade" not in scopes:
        raise DerivAPIError("DerivTokenNeedsTradePermission")
    account_id = str(account.get("loginid", ""))
    if not account_id:
        raise DerivAPIError("DerivAccountIdMissing")
    credential.account_id = account_id[:32]
    credential.currency = str(account.get("currency", ""))[:8]
    credential.is_virtual = bool(account.get("is_virtual", 0))
    credential.save()
    profile = get_profile(user)
    profile.enabled = False
    profile.emergency_stop = True
    profile.live_trading_authorized = False
    profile.save(update_fields=["enabled", "emergency_stop", "live_trading_authorized", "updated_at"])
    audit(user, "credential_connected", {"account_id": credential.account_id,
                                          "is_virtual": credential.is_virtual,
                                          "currency": credential.currency})
    return {"account_id": credential.account_id, "is_virtual": credential.is_virtual,
            "currency": credential.currency}


def profile_status(profile: TradingProfile) -> dict:
    today = timezone.localdate()
    pnl = TradeOrder.objects.filter(user=profile.user, status__in=("open", "closed"))\
        .filter(Q(created_at__date=today) | Q(closed_at__date=today))\
        .aggregate(total=Sum("profit_loss"))["total"] or Decimal("0")
    return {"daily_pnl": str(pnl), "live_authorized": profile.live_trading_authorized,
            "enabled": profile.enabled, "emergency_stop": profile.emergency_stop}


def _risk_gate(profile: TradingProfile, signal: Signal) -> tuple[bool, str, Decimal]:
    confidence = Decimal(str(signal.confidence)) if signal.confidence is not None else None
    age = signal.evidence.get("data_age_bars")
    if age is None or float(age) > settings.STALE_AFTER_BARS:
        return False, "stale_signal", Decimal("0"), None
    if signal.direction not in ("BUY", "SELL"):
        return False, "signal_not_trade", Decimal("0"), None
    if signal.pair not in DERIV_PAIRS or signal.pair not in profile.pairs:
        return False, "pair_not_enabled", Decimal("0"), None
    if signal.timeframe != profile.timeframe:
        return False, "timeframe_mismatch", Decimal("0"), None
    if profile.ml_model_id:
        if not profile.ml_model.approved or profile.ml_model.timeframe != signal.timeframe:
            return False, "selected_model_unavailable", Decimal("0"), None
        try:
            ev, latest, _, _, _ = analyse(signal.pair, signal.timeframe)
            if pd.Timestamp(latest["bar_open_time"]).to_pydatetime() != signal.bar_open_time:
                return False, "stale_signal", Decimal("0"), None
            direction = 1 if signal.direction == "BUY" else -1
            ml_info = score_setup(ev, len(ev) - 1, direction, signal.timeframe,
                                  model_version=profile.ml_model)
        except Exception:
            return False, "selected_model_unavailable", Decimal("0"), None
        if not ml_info.get("available"):
            return False, "selected_model_unavailable", Decimal("0"), None
        confidence = Decimal(str(round(ml_info["probability"] * 100, 1)))
    if confidence is None or confidence < profile.min_confidence:
        return False, "confidence_below_minimum", Decimal("0"), None
    if profile.contract_type != "AUTO" and profile.contract_type != ("CALL" if signal.direction == "BUY" else "PUT"):
        return False, "contract_type_direction_mismatch", Decimal("0"), None
    current_time = timezone.localtime().time().replace(tzinfo=None)
    in_schedule = (profile.schedule_start <= current_time <= profile.schedule_end
                   if profile.schedule_start <= profile.schedule_end
                   else current_time >= profile.schedule_start or current_time <= profile.schedule_end)
    if not in_schedule:
        return False, "outside_schedule", Decimal("0"), None
    if profile.account_balance <= 0 or profile.max_stake <= 0:
        return False, "balance_or_stake_not_configured", Decimal("0"), None
    stake = min(profile.max_stake, profile.account_balance * profile.risk_percent / Decimal("100"))
    if stake <= 0:
        return False, "invalid_stake", Decimal("0"), None
    today = timezone.localdate()
    daily_orders = TradeOrder.objects.filter(user=profile.user, status__in=("open", "closed"))\
        .filter(Q(created_at__date=today) | Q(closed_at__date=today))
    daily_pnl = daily_orders.aggregate(total=Sum("profit_loss"))["total"] or Decimal("0")
    if profile.max_daily_loss > 0 and daily_pnl <= -profile.max_daily_loss:
        profile.enabled = False
        profile.emergency_stop = True
        profile.save(update_fields=["enabled", "emergency_stop", "updated_at"])
        audit(profile.user, "maximum_daily_loss_reached", {"daily_pnl": str(daily_pnl)})
        return False, "maximum_daily_loss_reached", Decimal("0"), None
    if profile.daily_profit_target > 0 and daily_pnl >= profile.daily_profit_target:
        profile.enabled = False
        profile.emergency_stop = True
        profile.save(update_fields=["enabled", "emergency_stop", "updated_at"])
        audit(profile.user, "daily_profit_target_reached", {"daily_pnl": str(daily_pnl)})
        return False, "daily_profit_target_reached", Decimal("0"), None
    active = TradeOrder.objects.filter(user=profile.user, status__in=("queued", "executing", "open")).count()
    if active >= profile.max_concurrent_trades:
        return False, "maximum_concurrent_trades", Decimal("0"), None
    hour_start = timezone.now().replace(minute=0, second=0, microsecond=0)
    recent_count = TradeOrder.objects.filter(user=profile.user, created_at__gte=hour_start)\
        .exclude(status__in=("rejected", "failed")).count()
    if recent_count >= profile.max_trades_per_hour:
        return False, "maximum_trading_frequency", Decimal("0"), None
    return True, "", stake.quantize(Decimal("0.01")), confidence


def prepare_signal(user, signal: Signal) -> TradeOrder:
    profile = get_profile(user)
    key = f"signal-{signal.pk}"
    existing = TradeOrder.objects.filter(user=user, idempotency_key=key).first()
    if existing:
        return existing
    allowed, reason, stake, confidence = _risk_gate(profile, signal)
    if not allowed:
        audit(user, "signal_rejected", {"signal_id": signal.pk, "reason": reason,
              "confidence": str(confidence) if confidence is not None else None,
              "ml_model": profile.ml_model.name if profile.ml_model_id else None})
        raise ValueError(reason)
    status = {"manual": "recommended", "semi_auto": "pending_approval", "automatic": "queued"}[profile.mode]
    if profile.mode == "automatic":
        if not profile.enabled or profile.emergency_stop:
            raise ValueError("automatic_trading_stopped")
        credential = DerivCredential.objects.filter(user=user).first()
        if not credential:
            raise ValueError("deriv_account_not_connected")
        if credential.is_virtual is False and not profile.live_trading_authorized:
            raise ValueError("live_trading_not_authorized")
    try:
        order, created = TradeOrder.objects.get_or_create(
            user=user, idempotency_key=key,
            defaults={"signal": signal, "symbol": signal.pair, "direction": signal.direction,
                      "contract_type": "CALL" if signal.direction == "BUY" else "PUT",
                      "currency": (getattr(user, "deriv_credential", None).currency
                                   if hasattr(user, "deriv_credential") else "USD") or "USD",
                      "stake": stake, "duration": profile.duration, "duration_unit": profile.duration_unit,
                      "confidence": confidence, "status": status,
                      "stop_loss_amount": profile.stop_loss_amount,
                      "take_profit_amount": profile.take_profit_amount})
    except IntegrityError:
        order, created = TradeOrder.objects.get(user=user, idempotency_key=key), False
    if created:
        audit(user, "trade_recommended", {"signal_id": signal.pk, "mode": profile.mode,
              "stake": str(stake), "status": status, "confidence": str(confidence),
              "ml_model": profile.ml_model.name if profile.ml_model_id else "active_default"}, order)
    return order


def execute_order(order: TradeOrder) -> TradeOrder:
    """Submit one queued/approved order. The executing state is a non-retryable idempotency latch."""
    with transaction.atomic():
        locked = TradeOrder.objects.select_for_update().get(pk=order.pk)
        if locked.status not in ("queued", "pending_approval"):
            return locked
        profile = get_profile(locked.user)
        if profile.emergency_stop or not profile.enabled:
            raise ValueError("trading_stopped")
        credential = DerivCredential.objects.get(user=locked.user)
        if credential.is_virtual is False and not profile.live_trading_authorized:
            raise ValueError("live_trading_not_authorized")
        locked.status = "executing"
        locked.save(update_fields=["status"])
    try:
        with DerivClient(credential.get_token()) as client:
            account = client.authorize()
            if bool(account.get("is_virtual", 0)) != credential.is_virtual:
                raise DerivAPIError("DerivAccountChanged")
            if str(account.get("loginid", "")) != credential.account_id:
                raise DerivAPIError("DerivAccountChanged")
            quote = client.proposal(symbol=locked.symbol, contract_type=locked.contract_type,
                                    amount=float(locked.stake), currency=locked.currency,
                                    duration=locked.duration, duration_unit=locked.duration_unit)
            proposal_id = str(quote.get("id", ""))
            ask_price = Decimal(str(quote.get("ask_price", "0")))
            if not proposal_id or ask_price <= 0 or ask_price > locked.stake:
                raise DerivAPIError("DerivProposalOutsideStakeLimit")
            bought = client.buy(proposal_id, float(locked.stake))
        locked.proposal_id = proposal_id
        locked.contract_id = str(bought.get("contract_id", "")) or None
        locked.entry_price = Decimal(str(bought.get("buy_price", ask_price)))
        locked.status = "open" if locked.contract_id else "failed"
        locked.opened_at = timezone.now() if locked.contract_id else None
        if not locked.contract_id:
            locked.error_code = "DerivMissingContractId"
        locked.save(update_fields=["proposal_id", "contract_id", "entry_price", "status", "opened_at", "error_code"])
        audit(locked.user, "trade_opened" if locked.contract_id else "trade_failed",
              {"symbol": locked.symbol, "contract_id": locked.contract_id,
               "error_code": locked.error_code}, locked)
    except (DerivAPIError, DerivCredential.DoesNotExist, ValueError) as exc:
        locked.status = "failed"
        locked.error_code = getattr(exc, "code", str(exc))[:64]
        locked.save(update_fields=["status", "error_code"])
        audit(locked.user, "trade_failed", {"error_code": locked.error_code}, locked)
    except Exception as exc:
        locked.status = "failed"
        locked.error_code = f"Internal{exc.__class__.__name__}"[:64]
        locked.save(update_fields=["status", "error_code"])
        log.exception("Deriv execution failed for order %s", locked.pk)
        audit(locked.user, "trade_failed", {"error_code": locked.error_code}, locked)
    return locked


def close_position(user, order_id: int) -> TradeOrder:
    order = TradeOrder.objects.get(pk=order_id, user=user, status="open")
    credential = DerivCredential.objects.get(user=user)
    with DerivClient(credential.get_token()) as client:
        account = client.authorize()
        if bool(account.get("is_virtual", 0)) != credential.is_virtual or \
                str(account.get("loginid", "")) != credential.account_id:
            raise DerivAPIError("DerivAccountChanged")
        sold = client.sell(order.contract_id)
    order.status = "closed"
    order.profit_loss = Decimal(str(sold.get("sold_for", 0))) - order.stake
    order.exit_price = Decimal(str(sold.get("sold_for", 0)))
    order.closed_at = timezone.now()
    order.save(update_fields=["status", "profit_loss", "exit_price", "closed_at"])
    audit(user, "position_manually_closed", {"contract_id": order.contract_id,
          "profit_loss": str(order.profit_loss)}, order)
    return order


def approve_order(user, order_id: int) -> TradeOrder:
    order = TradeOrder.objects.get(pk=order_id, user=user)
    profile = get_profile(user)
    if profile.mode != "semi_auto" or order.status != "pending_approval":
        raise ValueError("approval_not_available")
    allowed, reason, stake, _ = _risk_gate(profile, order.signal) if order.signal_id else (
        False, "signal_missing", Decimal("0"), None)
    if not allowed or stake != order.stake:
        raise ValueError(reason or "risk_settings_changed")
    credential = DerivCredential.objects.filter(user=user).first()
    if not credential:
        raise ValueError("deriv_account_not_connected")
    if credential.is_virtual is False and not profile.live_trading_authorized:
        raise ValueError("live_trading_not_authorized")
    audit(user, "trade_approved", {"order_id": order.pk}, order)
    order.status = "queued"
    order.save(update_fields=["status"])
    return execute_order(order)


def manage_open_positions(user=None):
    profiles = TradingProfile.objects.filter(user=user) if user else TradingProfile.objects.all()
    results = {"checked": 0, "closed": 0, "errors": 0}
    for profile in profiles:
        orders = TradeOrder.objects.filter(user=profile.user, status="open")
        if not orders.exists():
            continue
        credential = DerivCredential.objects.filter(user=profile.user).first()
        if not credential:
            results["errors"] += orders.count()
            continue
        try:
            with DerivClient(credential.get_token()) as client:
                account = client.authorize()
                if bool(account.get("is_virtual", 0)) != credential.is_virtual:
                    raise DerivAPIError("DerivAccountChanged")
                if str(account.get("loginid", "")) != credential.account_id:
                    raise DerivAPIError("DerivAccountChanged")
                for order in orders:
                    results["checked"] += 1
                    contract = client.open_contract(order.contract_id)
                    order.profit_loss = Decimal(str(contract.get("profit", "0")))
                    order.save(update_fields=["profit_loss"])
                    if contract.get("is_sold") or contract.get("is_expired"):
                        order.status = "closed"
                        order.exit_price = Decimal(str(contract.get("sell_price", "0")))
                        order.closed_at = timezone.now()
                        order.save(update_fields=["status", "profit_loss", "exit_price", "closed_at"])
                        audit(profile.user, "trade_closed", {"contract_id": order.contract_id,
                              "profit_loss": str(order.profit_loss)}, order)
                        results["closed"] += 1
                        continue
                    profit = order.profit_loss
                    stop_hit = order.stop_loss_amount > 0 and profit <= -order.stop_loss_amount
                    target_hit = order.take_profit_amount > 0 and profit >= order.take_profit_amount
                    if stop_hit or target_hit:
                        sold = client.sell(order.contract_id)
                        order.status = "closed"
                        order.profit_loss = Decimal(str(sold.get("sold_for", 0))) - order.stake
                        order.exit_price = Decimal(str(sold.get("sold_for", 0)))
                        order.closed_at = timezone.now()
                        order.save(update_fields=["status", "profit_loss", "exit_price", "closed_at"])
                        audit(profile.user, "position_exit_triggered", {"contract_id": order.contract_id,
                              "reason": "stop_loss" if stop_hit else "take_profit",
                              "profit_loss": str(order.profit_loss)}, order)
                        results["closed"] += 1
                today = timezone.localdate()
                daily_pnl = TradeOrder.objects.filter(
                    user=profile.user, status__in=("open", "closed"))\
                    .filter(Q(created_at__date=today) | Q(closed_at__date=today))\
                    .aggregate(total=Sum("profit_loss"))["total"] or Decimal("0")
                loss_hit = profile.max_daily_loss > 0 and daily_pnl <= -profile.max_daily_loss
                target_hit = profile.daily_profit_target > 0 and daily_pnl >= profile.daily_profit_target
                if loss_hit or target_hit:
                    profile.enabled = False
                    profile.emergency_stop = True
                    profile.save(update_fields=["enabled", "emergency_stop", "updated_at"])
                    reason = "maximum_daily_loss_reached" if loss_hit else "daily_profit_target_reached"
                    audit(profile.user, reason, {"daily_pnl": str(daily_pnl)})
                    for order in TradeOrder.objects.filter(user=profile.user, status="open"):
                        try:
                            sold = client.sell(order.contract_id)
                            order.status = "closed"
                            order.profit_loss = Decimal(str(sold.get("sold_for", 0))) - order.stake
                            order.exit_price = Decimal(str(sold.get("sold_for", 0)))
                            order.closed_at = timezone.now()
                            order.save(update_fields=["status", "profit_loss", "exit_price", "closed_at"])
                            audit(profile.user, "daily_limit_exit", {"contract_id": order.contract_id,
                                  "reason": reason, "profit_loss": str(order.profit_loss)}, order)
                            results["closed"] += 1
                        except Exception as exc:
                            results["errors"] += 1
                            code = getattr(exc, "code", f"Internal{exc.__class__.__name__}")
                            audit(profile.user, "daily_limit_exit_error", {"contract_id": order.contract_id,
                                  "error_code": code[:64]}, order)
        except Exception as exc:
            results["errors"] += 1
            code = getattr(exc, "code", f"Internal{exc.__class__.__name__}")
            audit(profile.user, "position_monitor_error", {"error_code": code[:64]})
    return results


def run_automatic_trading():
    """Scheduled scanner: only explicitly enabled, un-stopped automatic profiles can submit trades."""
    results = {"profiles": 0, "signals": 0, "orders": 0, "errors": 0}
    for profile in TradingProfile.objects.filter(mode="automatic", enabled=True, emergency_stop=False):
        results["profiles"] += 1
        for pair in profile.pairs:
            if pair not in DERIV_PAIRS:
                continue
            try:
                ingest_pair(pair, profile.timeframe, outputsize=500)
                signal = scan_pair(pair, profile.timeframe)
                if signal.direction not in ("BUY", "SELL"):
                    audit(profile.user, "signal_observed", {"signal_id": signal.pk, "direction": signal.direction,
                          "confidence": signal.confidence})
                    continue
                results["signals"] += 1
                order = prepare_signal(profile.user, signal)
                if order.status == "queued":
                    execute_order(order)
                    results["orders"] += 1
            except (ValueError, DerivAPIError) as exc:
                results["errors"] += 1
                audit(profile.user, "automatic_cycle_blocked", {"pair": pair,
                      "error_code": getattr(exc, "code", str(exc))[:64]})
            except Exception as exc:
                results["errors"] += 1
                log.exception("Automatic cycle failed for user %s pair %s", profile.user_id, pair)
                audit(profile.user, "automatic_cycle_error", {"pair": pair,
                      "error_code": f"Internal{exc.__class__.__name__}"[:64]})
    return results
