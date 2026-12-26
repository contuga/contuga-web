from django.urls import path

from . import views

urlpatterns = [
    path("", views.TransactionListView.as_view(), name="list"),
    path("export/", views.TransactionExportView.as_view(), name="export"),
    path("<uuid:pk>/", views.TransactionDetailView.as_view(), name="detail"),
    path(
        "transfer/",
        views.InternalTransferFormView.as_view(),
        name="internal_transfer_form",
    ),
    path(
        "transfer/success/",
        views.InternalTransferSuccessView.as_view(),
        name="internal_transfer_success",
    ),
    path("<uuid:pk>/receipt/", views.TransactionReceiptView.as_view(), name="receipt"),
    path("receipt/parse/", views.ReceiptParseView.as_view(), name="receipt_parse"),
    path("change/", views.TransactionBulkUpdateView.as_view(), name="bulk_update"),
    path("new/", views.TransactionCreateView.as_view(), name="create"),
    path("<uuid:pk>/update/", views.TransactionUpdateView.as_view(), name="update"),
    path("<uuid:pk>/delete/", views.TransactionDeleteView.as_view(), name="delete"),
]
