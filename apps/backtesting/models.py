from django.conf import settings
from django.db import models


class BacktestRun(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    pair = models.CharField(max_length=10)
    timeframe = models.CharField(max_length=4)
    date_from = models.DateTimeField(null=True, blank=True)
    date_to = models.DateTimeField(null=True, blank=True)
    bars = models.IntegerField(default=0)
    params = models.JSONField(default=dict)
    spread_pips = models.FloatField()
    risk_per_trade_zar = models.FloatField()
    account_zar = models.FloatField()
    metrics = models.JSONField(default=dict)
    by_session = models.JSONField(default=dict)
    stability = models.JSONField(default=list)
    equity = models.JSONField(default=list)
    unresolved_trades = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class BacktestTrade(models.Model):
    run = models.ForeignKey(BacktestRun, related_name="trades", on_delete=models.CASCADE)
    direction = models.CharField(max_length=4)
    signal_time = models.DateTimeField()
    entry_time = models.DateTimeField()
    exit_time = models.DateTimeField()
    entry_price = models.FloatField()
    stop_loss = models.FloatField()
    take_profit = models.FloatField()
    exit_price = models.FloatField()
    result = models.CharField(max_length=8)          # TP / SL / TIMEOUT
    r_multiple = models.FloatField()
    pnl_zar = models.FloatField()
    bars_held = models.IntegerField()
    rule_score = models.FloatField()
    session = models.CharField(max_length=20)
    ambiguous = models.BooleanField(default=False)

    class Meta:
        ordering = ["entry_time"]
        indexes = [models.Index(fields=["run", "entry_time"])]
