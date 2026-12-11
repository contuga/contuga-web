from django.urls import path

from . import views

urlpatterns = [
    path("", views.CategoryListView.as_view(), name="list"),
    path("<uuid:pk>/", views.CategoryDetailView.as_view(), name="detail"),
    path("new/", views.CategoryCreateView.as_view(), name="create"),
    path("<uuid:pk>/update/", views.CategoryUpdateView.as_view(), name="update"),
    path("<uuid:pk>/delete/", views.CategoryDeleteView.as_view(), name="delete"),
    path("rules/", views.CategoryRuleListView.as_view(), name="rules"),
    path(
        "rules/suggest/", views.CategoryRuleSuggestView.as_view(), name="rule-suggest"
    ),
    path("rules/apply/", views.CategoryRuleApplyView.as_view(), name="rule-apply"),
    path("rules/new/", views.CategoryRuleCreateView.as_view(), name="rule-create"),
    path(
        "rules/<int:pk>/update/",
        views.CategoryRuleUpdateView.as_view(),
        name="rule-update",
    ),
    path(
        "rules/<int:pk>/delete/",
        views.CategoryRuleDeleteView.as_view(),
        name="rule-delete",
    ),
    path(
        "rules/<int:pk>/<str:action>/",
        views.CategoryRuleActionView.as_view(),
        name="rule-action",
    ),
]
