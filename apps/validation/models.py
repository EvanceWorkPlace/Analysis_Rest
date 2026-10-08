from django.conf import settings
from django.db import models


class ValidationRun(models.Model):
    """Bar-level confusion matrix for the rule engine over a stored history window."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    pair = models.CharField(max_length=10)
    timeframe = models.CharField(max_length=4)
    period_from = models.DateTimeField(null=True)
    period_to = models.DateTimeField(null=True)
    bars = models.IntegerField(default=0)
    params = models.JSONField(default=dict)
    tp = models.IntegerField(default=0)
    fp = models.IntegerField(default=0)
    tn = models.IntegerField(default=0)
    fn = models.IntegerField(default=0)
    result = models.JSONField(default=dict)         # precision, recall, MCC, break-even, exclusions, ...
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
