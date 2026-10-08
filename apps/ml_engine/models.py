from django.db import models


class ModelVersion(models.Model):
    """Registry entry for a trained model. The file's SHA-256 is verified before it is ever loaded."""

    name = models.CharField(max_length=80, unique=True)
    timeframe = models.CharField(max_length=4)
    pairs = models.JSONField(default=list)
    file_name = models.CharField(max_length=200, blank=True)
    sha256 = models.CharField(max_length=64, blank=True)
    threshold = models.FloatField(null=True, blank=True)
    report = models.JSONField(default=dict)
    approved = models.BooleanField(default=False)    # passed the minimum out-of-sample bars
    active = models.BooleanField(default=False)      # the model used for live scoring
    trained_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-trained_at"]
