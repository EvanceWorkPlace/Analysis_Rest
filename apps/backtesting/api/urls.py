from django.urls import path

from . import views

urlpatterns = [
    path("", views.BacktestListCreate.as_view()),
    path("<int:pk>/", views.BacktestDetail.as_view()),
]
