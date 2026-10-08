from django.contrib import admin

from .models import Signal


@admin.register(Signal)
class SignalAdmin(admin.ModelAdmin):
    list_display = ("pair", "timeframe", "bar_open_time", "direction", "rule_score", "confidence", "outcome")
    list_filter = ("pair", "timeframe", "direction", "outcome")
