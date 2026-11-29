from django.urls import path

from . import views

urlpatterns = [
    path("<str:provider>/", views.CredentialFormView.as_view(), name="credential-form"),
    path(
        "<str:provider>/models/",
        views.ModelListView.as_view(),
        name="models",
    ),
    path(
        "<str:provider>/delete/",
        views.CredentialDeleteView.as_view(),
        name="credential-delete",
    ),
]
