from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.signals.models import Signal


class TradingProfile(models.Model):
    MODES = [("manual", "Manual"), ("semi_auto", "Semi-automatic"), ("automatic", "Fully automatic")]
    CONTRACT_TYPES = [("AUTO", "Follow signal"), ("CALL", "Rise only"), ("PUT", "Fall only")]
    TIMEFRAMES = [("5m", "5 minutes"), ("15m", "15 minutes"),
                  ("1h", "1 hour"), ("4h", "4 hours"), ("1d", "1 day")]
    DURATION_UNITS = [("t", "Ticks"), ("s", "Seconds"), ("m", "Minutes"), ("h", "Hours"), ("d", "Days")]
    LLM_PROVIDERS = [("none", "Disabled"), ("openai", "OpenAI"), ("anthropic", "Anthropic"), ("google", "Google")]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="trading_profile")
    mode = models.CharField(max_length=12, choices=MODES, default="manual")
    enabled = models.BooleanField(default=False)
    emergency_stop = models.BooleanField(default=True)
    live_trading_authorized = models.BooleanField(default=False)
    account_balance = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    max_stake = models.DecimalField(max_digits=14, decimal_places=2, default=1)
    risk_percent = models.DecimalField(max_digits=5, decimal_places=2, default=1,
                                       validators=[MinValueValidator(0.01), MaxValueValidator(5)])
    stop_loss_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    take_profit_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    max_daily_loss = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    daily_profit_target = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    pairs = models.JSONField(default=list)
    timeframe = models.CharField(max_length=4, choices=TIMEFRAMES, default="15m")
    contract_type = models.CharField(max_length=4, choices=CONTRACT_TYPES, default="AUTO")
    duration = models.PositiveSmallIntegerField(default=5, validators=[MinValueValidator(1), MaxValueValidator(365)])
    duration_unit = models.CharField(max_length=1, choices=DURATION_UNITS, default="m")
    min_confidence = models.DecimalField(max_digits=5, decimal_places=2, default=80,
                                         validators=[MinValueValidator(0), MaxValueValidator(100)])
    max_trades_per_hour = models.PositiveSmallIntegerField(default=2, validators=[MaxValueValidator(60)])
    max_concurrent_trades = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(10)])
    schedule_start = models.TimeField(default="00:00")
    schedule_end = models.TimeField(default="23:59")
    llm_provider = models.CharField(max_length=9, choices=LLM_PROVIDERS, default="none")
    llm_model = models.CharField(max_length=100, blank=True)
    ml_model = models.ForeignKey("ml_engine.ModelVersion", null=True, blank=True, on_delete=models.SET_NULL)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "trading profile"

    def __str__(self):
        return f"Trading profile for user {self.user_id}"


class DerivCredential(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="deriv_credential")
    encrypted_token = models.TextField()
    account_id = models.CharField(max_length=32, blank=True)
    currency = models.CharField(max_length=8, blank=True)
    is_virtual = models.BooleanField(null=True, default=None)
    updated_at = models.DateTimeField(auto_now=True)

    @staticmethod
    def _fernet():
        key = getattr(settings, "DERIV_TOKEN_ENCRYPTION_KEY", "")
        if not key:
            raise ImproperlyConfigured("Set DERIV_TOKEN_ENCRYPTION_KEY to enable Deriv token storage.")
        try:
            return Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise ImproperlyConfigured("DERIV_TOKEN_ENCRYPTION_KEY must be a valid Fernet key.") from exc

    def set_token(self, token: str):
        if not isinstance(token, str) or not token.strip():
            raise ValueError("A non-empty Deriv API token is required.")
        self.encrypted_token = self._fernet().encrypt(token.strip().encode("utf-8")).decode("ascii")

    def get_token(self) -> str:
        try:
            return self._fernet().decrypt(self.encrypted_token.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError) as exc:
            raise ImproperlyConfigured("Stored Deriv credentials could not be decrypted.") from exc

    def __str__(self):
        return f"Deriv credential for user {self.user_id}"


class TradeOrder(models.Model):
    STATUSES = [(value, value.replace("_", " ").title()) for value in (
        "recommended", "pending_approval", "queued", "executing", "open", "closed", "rejected", "failed")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="deriv_orders")
    signal = models.ForeignKey(Signal, null=True, blank=True, on_delete=models.SET_NULL, related_name="deriv_orders")
    idempotency_key = models.CharField(max_length=80)
    contract_id = models.CharField(max_length=40, null=True, blank=True, unique=True)
    proposal_id = models.CharField(max_length=80, blank=True)
    symbol = models.CharField(max_length=20)
    direction = models.CharField(max_length=4)
    contract_type = models.CharField(max_length=8)
    currency = models.CharField(max_length=8, default="USD")
    stake = models.DecimalField(max_digits=14, decimal_places=2)
    duration = models.PositiveSmallIntegerField()
    duration_unit = models.CharField(max_length=1)
    confidence = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUSES, default="queued", db_index=True)
    entry_price = models.DecimalField(max_digits=20, decimal_places=8, null=True, blank=True)
    exit_price = models.DecimalField(max_digits=20, decimal_places=8, null=True, blank=True)
    profit_loss = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    stop_loss_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    take_profit_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    error_code = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    opened_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "idempotency_key"], name="uniq_user_trade_idempotency")]
        indexes = [models.Index(fields=["user", "status"], name="trade_user_status")]

    def __str__(self):
        return f"{self.symbol} {self.direction} {self.status}"


class TradingAuditEvent(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    order = models.ForeignKey(TradeOrder, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_events")
    event = models.CharField(max_length=48, db_index=True)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.event
