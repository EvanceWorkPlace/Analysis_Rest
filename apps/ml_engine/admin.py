from django.contrib import admin

from .models import ModelVersion


@admin.register(ModelVersion)
class ModelVersionAdmin(admin.ModelAdmin):
    list_display = ("name", "timeframe", "approved", "active", "trained_at")
    readonly_fields = ("sha256", "report")
