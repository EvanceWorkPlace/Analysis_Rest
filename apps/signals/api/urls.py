from django.urls import path

from . import views

urlpatterns = [
    path("opportunities/", views.Opportunities.as_view()),
    path("scan/", views.Scan.as_view()),
    path("chart/", views.Chart.as_view()),
    path("status/", views.Status.as_view()),
    path("<int:pk>/", views.SignalDetail.as_view()),
]
