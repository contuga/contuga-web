from django.urls import path

from . import views

urlpatterns = [
    path("", views.PortfolioListView.as_view(), name="list"),
    path("analytics/", views.AnalyticsView.as_view(), name="analytics"),
    path("add/", views.PortfolioCreateView.as_view(), name="create"),
    path("<uuid:pk>/", views.PortfolioDetailView.as_view(), name="detail"),
    path("<uuid:pk>/edit/", views.PortfolioUpdateView.as_view(), name="update"),
    path("<uuid:pk>/delete/", views.PortfolioDeleteView.as_view(), name="delete"),
    path("<uuid:portfolio>/prices/", views.PricesView.as_view(), name="prices"),
    path(
        "<uuid:portfolio>/trades/add/",
        views.TradeCreateView.as_view(),
        name="trade_create",
    ),
    path(
        "<uuid:portfolio>/trades/<uuid:pk>/",
        views.TradeUpdateView.as_view(),
        name="trade_update",
    ),
    path(
        "<uuid:portfolio>/trades/<uuid:pk>/delete/",
        views.TradeDeleteView.as_view(),
        name="trade_delete",
    ),
    path(
        "<uuid:portfolio>/payments/add/",
        views.PaymentCreateView.as_view(),
        name="payment_create",
    ),
    path(
        "<uuid:portfolio>/payments/<uuid:pk>/",
        views.PaymentUpdateView.as_view(),
        name="payment_update",
    ),
    path(
        "<uuid:portfolio>/payments/<uuid:pk>/delete/",
        views.PaymentDeleteView.as_view(),
        name="payment_delete",
    ),
    path("sectors/", views.SectorsView.as_view(), name="sectors"),
    path(
        "sectors/suggest/",
        views.SuggestSectorsView.as_view(),
        name="suggest_sectors",
    ),
    path(
        "instruments/<uuid:pk>/",
        views.InstrumentUpdateView.as_view(),
        name="instrument",
    ),
    path(
        "instruments/<uuid:pk>/suggest-sector/",
        views.SuggestSectorView.as_view(),
        name="suggest_sector",
    ),
]
