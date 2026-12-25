from django.contrib import admin

from .models import TradeOrder, TradingAuditEvent, TradingProfile


@admin.register(TradingProfile)
class TradingProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "mode", "enabled", "emergency_stop", "live_trading_authorized")
    readonly_fields = ("updated_at",)


@admin.register(TradeOrder)
class TradeOrderAdmin(admin.ModelAdmin):
    list_display = ("symbol", "direction", "stake", "status", "created_at", "closed_at")
    list_filter = ("status", "contract_type")
    readonly_fields = tuple(field.name for field in TradeOrder._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(TradingAuditEvent)
class TradingAuditEventAdmin(admin.ModelAdmin):
    list_display = ("event", "user", "order", "created_at")
    list_filter = ("event",)
    readonly_fields = tuple(field.name for field in TradingAuditEvent._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
