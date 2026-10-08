from django.db import models


class Signal(models.Model):
    """One decision for one pair/timeframe on one CLOSED bar. Re-scanning the same bar updates, never duplicates."""

    OUTCOMES = [("NA", "Not a trade"), ("PENDING", "Pending"), ("TP", "Target hit"),
                ("SL", "Stop hit"), ("TIMEOUT", "Timed out")]

    pair = models.CharField(max_length=10, db_index=True)
    timeframe = models.CharField(max_length=4)
    bar_open_time = models.DateTimeField()
    bar_close_time = models.DateTimeField()
    direction = models.CharField(max_length=4)                 # BUY / SELL / WAIT
    lean = models.CharField(max_length=8, default="NEUTRAL")
    gate = models.CharField(max_length=24, blank=True)
    net_score = models.FloatField(default=0)
    rule_score = models.FloatField(default=0)                  # 0-100 evidence agreement, NOT a probability
    confidence = models.FloatField(null=True, blank=True)      # shown to the user, see confidence_basis
    confidence_basis = models.CharField(max_length=40, blank=True)
    ml_probability = models.FloatField(null=True, blank=True)
    opportunity_score = models.FloatField(default=0)
    entry = models.FloatField(null=True, blank=True)
    stop_loss = models.FloatField(null=True, blank=True)
    take_profit = models.FloatField(null=True, blank=True)
    risk_pips = models.FloatField(null=True, blank=True)
    risk_reward = models.FloatField(null=True, blank=True)
    expected_minutes = models.IntegerField(null=True, blank=True)   # from measured history only
    max_minutes = models.IntegerField(null=True, blank=True)
    session = models.CharField(max_length=20, blank=True)
    evidence = models.JSONField(default=dict)
    explanation = models.JSONField(null=True, blank=True)
    explanation_source = models.CharField(max_length=20, blank=True)
    outcome = models.CharField(max_length=8, choices=OUTCOMES, default="NA")
    outcome_r = models.FloatField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-bar_open_time"]
        constraints = [models.UniqueConstraint(fields=["pair", "timeframe", "bar_open_time"], name="uniq_signal_bar")]
        indexes = [models.Index(fields=["pair", "timeframe", "-bar_open_time"], name="signal_lookup"),
                   models.Index(fields=["outcome"], name="signal_outcome")]
