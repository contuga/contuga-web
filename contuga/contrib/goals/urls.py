from django.urls import path

from . import views

urlpatterns = [
    path("", views.GoalListView.as_view(), name="list"),
    path("new/", views.GoalCreateView.as_view(), name="create"),
    path("<uuid:pk>/update/", views.GoalUpdateView.as_view(), name="update"),
    path("<uuid:pk>/delete/", views.GoalDeleteView.as_view(), name="delete"),
]
