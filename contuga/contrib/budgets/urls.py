from django.urls import path

from . import views

urlpatterns = [
    path("", views.BudgetListView.as_view(), name="list"),
    path("new/", views.BudgetCreateView.as_view(), name="create"),
    path("<uuid:pk>/update/", views.BudgetUpdateView.as_view(), name="update"),
    path("<uuid:pk>/delete/", views.BudgetDeleteView.as_view(), name="delete"),
]
