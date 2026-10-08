from django.urls import path

from . import views

urlpatterns = [
    path("run/", views.RunValidation.as_view()),
    path("latest/", views.LatestValidation.as_view()),
    path("forward/", views.ForwardResults.as_view()),
]
