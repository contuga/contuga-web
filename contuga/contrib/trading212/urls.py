from django.urls import path

from . import views

urlpatterns = [
    path("", views.DetailView.as_view(), name="detail"),
    path("connect/", views.ConnectView.as_view(), name="connect"),
    path("accounts/", views.AccountsView.as_view(), name="accounts"),
    path("sync/", views.SyncView.as_view(), name="sync"),
    path("disconnect/", views.DisconnectView.as_view(), name="disconnect"),
]
