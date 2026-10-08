from django.urls import path

from . import views

urlpatterns = [path("signals/<int:pk>/explanation/", views.Explanation.as_view())]
