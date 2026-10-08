from django.contrib import admin

from .models import BacktestRun, BacktestTrade

admin.site.register(BacktestRun)
admin.site.register(BacktestTrade)
