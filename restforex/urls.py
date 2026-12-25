from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/market-data/", include("apps.market_data.api.urls")),
    path("api/signals/", include("apps.signals.api.urls")),
    path("api/backtests/", include("apps.backtesting.api.urls")),
    path("api/validation/", include("apps.validation.api.urls")),
    path("api/ml/", include("apps.ml_engine.api.urls")),
    path("api/ai/", include("apps.ai_agent.api.urls")),
    path("api/trading/", include("apps.trading.api.urls")),
    path("", include("apps.dashboard.urls")),
]
