from django.urls import path

from . import views

urlpatterns = [
    path("pairs/", views.PairsView.as_view()),
    path("candles/", views.CandlesView.as_view()),
    path("quality/", views.QualityView.as_view()),
]
