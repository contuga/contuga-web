from django.urls import path

from . import views

urlpatterns = [
    path("", views.NotificationListView.as_view(), name="list"),
    path(
        "unsubscribe/<str:token>/",
        views.UnsubscribeView.as_view(),
        name="unsubscribe",
    ),
]
