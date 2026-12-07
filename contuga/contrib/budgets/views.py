from django.contrib.auth import mixins
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import generic
from rest_framework import permissions, viewsets

from contuga.mixins import OnlyAuthoredByCurrentUserMixin

from . import forms, models, serializers, utils


class BudgetFormMixin:
    model = models.Budget
    form_class = forms.BudgetForm
    success_url = reverse_lazy("budgets:list")

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}


class BudgetListView(mixins.LoginRequiredMixin, generic.TemplateView):
    template_name = "budgets/budget_list.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        context["month"] = today.replace(day=1)
        context["budgets"] = utils.get_budget_status(
            self.request.user, today.replace(day=1), today
        )
        return context


class BudgetCreateView(mixins.LoginRequiredMixin, BudgetFormMixin, generic.CreateView):
    pass


class BudgetUpdateView(
    OnlyAuthoredByCurrentUserMixin,
    mixins.LoginRequiredMixin,
    BudgetFormMixin,
    generic.UpdateView,
):
    pass


class BudgetDeleteView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.DeleteView
):
    model = models.Budget
    success_url = reverse_lazy("budgets:list")


class BudgetViewSet(viewsets.ModelViewSet):
    serializer_class = serializers.BudgetSerializer
    permission_classes = (permissions.IsAuthenticated,)
    http_method_names = ("get", "post", "put", "patch", "delete")

    def get_queryset(self):
        # drf-spectacular introspects views with an anonymous user.
        if getattr(self, "swagger_fake_view", False):
            return models.Budget.objects.none()
        return models.Budget.objects.filter(author=self.request.user).select_related(
            "category", "currency"
        )

    def perform_create(self, serializer):
        serializer.save(author=self.request.user)
