from django.urls import path

from . import views

urlpatterns = [
    path("", views.AnalyticsView.as_view(), name="list"),
    path("summary/", views.SummaryView.as_view(), name="summary"),
]
