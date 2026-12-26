from django.contrib.auth import mixins
from django.urls import reverse_lazy
from django.views import generic
from rest_framework import permissions, viewsets

from contuga.mixins import OnlyAuthoredByCurrentUserMixin

from . import forms, models, serializers


class GoalFormMixin:
    model = models.Goal
    form_class = forms.GoalForm
    success_url = reverse_lazy("goals:list")

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}


class GoalListView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.ListView
):
    model = models.Goal

    def get_queryset(self):
        return super().get_queryset().select_related("account__currency")


class GoalCreateView(mixins.LoginRequiredMixin, GoalFormMixin, generic.CreateView):
    pass


class GoalUpdateView(
    OnlyAuthoredByCurrentUserMixin,
    mixins.LoginRequiredMixin,
    GoalFormMixin,
    generic.UpdateView,
):
    pass


class GoalDeleteView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.DeleteView
):
    model = models.Goal
    success_url = reverse_lazy("goals:list")


class GoalViewSet(viewsets.ModelViewSet):
    serializer_class = serializers.GoalSerializer
    permission_classes = (permissions.IsAuthenticated,)
    http_method_names = ("get", "post", "put", "patch", "delete")

    def get_queryset(self):
        # drf-spectacular introspects views with an anonymous user.
        if getattr(self, "swagger_fake_view", False):
            return models.Goal.objects.none()
        return models.Goal.objects.filter(author=self.request.user).select_related(
            "account"
        )

    def perform_create(self, serializer):
        serializer.save(author=self.request.user)
