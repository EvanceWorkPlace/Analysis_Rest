from django.db import models


class Candle(models.Model):
    """One CLOSED OHLCV bar. ``timestamp`` is the bar OPEN time in UTC."""

    pair = models.CharField(max_length=10, db_index=True)          # e.g. USD/ZAR
    timeframe = models.CharField(max_length=4)                     # 5m 15m 1h 4h 1d
    timestamp = models.DateTimeField()
    open = models.DecimalField(max_digits=20, decimal_places=8)
    high = models.DecimalField(max_digits=20, decimal_places=8)
    low = models.DecimalField(max_digits=20, decimal_places=8)
    close = models.DecimalField(max_digits=20, decimal_places=8)
    volume = models.DecimalField(max_digits=24, decimal_places=4, default=0)
    source = models.CharField(max_length=32, default="unknown")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["pair", "timeframe", "timestamp"], name="uniq_candle")]
        indexes = [models.Index(fields=["pair", "timeframe", "-timestamp"], name="candle_lookup")]
        ordering = ["timestamp"]

    def __str__(self):
        return f"{self.pair} {self.timeframe} {self.timestamp:%Y-%m-%d %H:%M}"
