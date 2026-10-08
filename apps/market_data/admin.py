from django.contrib import admin

from .models import Candle


@admin.register(Candle)
class CandleAdmin(admin.ModelAdmin):
    list_display = ("pair", "timeframe", "timestamp", "open", "high", "low", "close", "source")
    list_filter = ("pair", "timeframe", "source")
    date_hierarchy = "timestamp"
