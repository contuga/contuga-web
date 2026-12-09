from django.urls import path

from . import views

urlpatterns = [
    path("", views.CurrencyListView.as_view(), name="list"),
    path("<uuid:pk>/", views.CurrencyDetailView.as_view(), name="detail"),
    path("new/", views.CurrencyCreateView.as_view(), name="create"),
    path("<uuid:pk>/update/", views.CurrencyUpdateView.as_view(), name="update"),
    path("<uuid:pk>/delete/", views.CurrencyDeleteView.as_view(), name="delete"),
    path("rates/", views.ExchangeRateListView.as_view(), name="rates"),
    path("rates/new/", views.ExchangeRateCreateView.as_view(), name="rate-create"),
    path("rates/fetch/", views.ExchangeRateFetchView.as_view(), name="rate-fetch"),
    path(
        "rates/<uuid:pk>/update/",
        views.ExchangeRateUpdateView.as_view(),
        name="rate-update",
    ),
    path(
        "rates/<uuid:pk>/delete/",
        views.ExchangeRateDeleteView.as_view(),
        name="rate-delete",
    ),
]
