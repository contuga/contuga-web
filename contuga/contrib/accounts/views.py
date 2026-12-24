from django.contrib.auth import mixins
from django.http import HttpResponseRedirect
from django.urls import reverse_lazy
from django.views import generic
from rest_framework import permissions, viewsets

from contuga import views
from contuga.contrib.investments.models import Portfolio
from contuga.mixins import OnlyOwnedByCurrentUserMixin

from . import filters, models, serializers


class AccountCreateView(mixins.LoginRequiredMixin, generic.CreateView):
    model = models.Account
    fields = ("name", "currency", "description")

    def form_valid(self, form):
        form.instance.owner = self.request.user
        self.object = form.save()
        return HttpResponseRedirect(self.get_success_url())

    def get_form(self):
        form = super().get_form()

        currency_field = form.fields["currency"]
        currency_field.queryset = currency_field.queryset.filter(
            author=self.request.user
        )

        return form


class AccountListView(
    OnlyOwnedByCurrentUserMixin, mixins.LoginRequiredMixin, views.FilteredListView
):
    model = models.Account
    paginate_by = 20
    filterset_class = filters.AccountFilterSet

    def get_queryset(self):
        return super().get_queryset().select_related("currency", "portfolio")

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            portfolios=Portfolio.objects.filter(owner=self.request.user).select_related(
                "currency"
            ),
            **kwargs,
        )


class AccountDetailView(
    OnlyOwnedByCurrentUserMixin, mixins.LoginRequiredMixin, generic.DetailView
):
    model = models.Account

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .prefetch_related(
                "currency",
                "transactions",
                "transactions__income_counterpart",
                "transactions__category",
            )
            .prefetch_related("transactions__tags")
        )


class AccountUpdateView(
    OnlyOwnedByCurrentUserMixin, mixins.LoginRequiredMixin, generic.UpdateView
):
    model = models.Account
    fields = ("name", "description", "is_active")
    template_name = "accounts/account_update_form.html"

    def form_valid(self, form):
        form.instance.owner = self.request.user
        self.object = form.save()
        return HttpResponseRedirect(self.get_success_url())


class AccountDeleteView(
    OnlyOwnedByCurrentUserMixin, mixins.LoginRequiredMixin, generic.DeleteView
):
    model = models.Account
    success_url = reverse_lazy("accounts:list")


class AccountViewSet(viewsets.ModelViewSet):
    serializer_class = serializers.AccountSerializer
    http_method_names = ("get", "post", "put", "patch", "delete")

    def get_permissions(self):
        permission_classes = super().get_permissions()
        permission_classes.append(permissions.IsAuthenticated())
        return permission_classes

    def get_queryset(self):
        # drf-spectacular introspects views with an anonymous user.
        if getattr(self, "swagger_fake_view", False):
            return models.Account.objects.none()
        return models.Account.objects.filter(owner=self.request.user)

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)
