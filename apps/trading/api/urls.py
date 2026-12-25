from django.urls import path

from . import views

urlpatterns = [
    path("profile/", views.TradingProfileView.as_view()),
    path("credential/", views.DerivCredentialView.as_view()),
    path("authorize-live/", views.LiveAuthorizationView.as_view()),
    path("emergency-stop/", views.EmergencyStopView.as_view()),
    path("recommend/", views.RecommendTradeView.as_view()),
    path("orders/", views.TradeOrderListView.as_view()),
    path("orders/<int:pk>/approve/", views.ApproveTradeView.as_view()),
    path("orders/<int:pk>/reject/", views.RejectTradeView.as_view()),
    path("positions/", views.PositionsView.as_view()),
    path("positions/<int:pk>/close/", views.ClosePositionView.as_view()),
    path("audit/", views.TradingAuditView.as_view()),
]
