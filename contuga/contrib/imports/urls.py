from django.urls import path

from . import views

urlpatterns = [
    path("", views.ImportListView.as_view(), name="list"),
    path("new/", views.ImportUploadView.as_view(), name="upload"),
    path("<int:pk>/", views.ImportDetailView.as_view(), name="detail"),
    path("<int:pk>/columns/", views.ImportMappingView.as_view(), name="mapping"),
    path("<int:pk>/preview/", views.ImportPreviewView.as_view(), name="preview"),
    path("<int:pk>/undo/", views.ImportUndoView.as_view(), name="undo"),
]
