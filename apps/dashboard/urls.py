from django.urls import include, path

from . import views

urlpatterns = [
    path("", views.index, name="dashboard"),
    path("accounts/", include("django.contrib.auth.urls")),
]
