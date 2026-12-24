from django.contrib.auth import mixins
from django.http import HttpResponseRedirect
from django.views import generic
from rest_framework import permissions, viewsets

from contuga.contrib.categories import constants as category_constants
from contuga.contrib.receipts import constants as receipt_constants

from . import models, serializers


class BaseSettingsViewMixin:
    def get_object(self, queryset=None):
        self.kwargs[self.pk_url_kwarg] = getattr(self.request.user, self.pk_url_kwarg)
        return super().get_object(queryset=queryset)

    def get_queryset(self):
        return super().get_queryset().filter(user=self.request.user)


class SettingsDetailView(
    BaseSettingsViewMixin, mixins.LoginRequiredMixin, generic.DetailView
):
    model = models.Settings

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        credentials = {
            credential.provider: credential
            for credential in self.request.user.ai_credentials.all()
        }
        context["receipt_providers"] = [
            {"value": value, "label": label, "credential": credentials.get(value)}
            for value, label in receipt_constants.PROVIDER_CHOICES
        ]
        return context


class SettingsUpdateView(
    BaseSettingsViewMixin, mixins.LoginRequiredMixin, generic.UpdateView
):
    model = models.Settings
    fields = (
        "default_incomes_category",
        "default_expenditures_category",
        "default_account",
        "base_currency",
        "transactions_per_page",
        "email_reminders",
        "language",
        "receipt_provider",
        "receipt_fill_category",
        "receipt_fill_tags",
        "receipt_instructions",
        "analytics_summary",
        "dividend_tax_rate",
        "sale_tax_rate",
    )

    def get_form(self):
        form = super().get_form()

        form.fields["receipt_instructions"].widget.attrs.update(
            {"rows": 5, "maxlength": models.RECEIPT_INSTRUCTIONS_MAX_LENGTH}
        )

        default_incomes_category_field = form.fields["default_incomes_category"]
        default_incomes_category_field.queryset = (
            default_incomes_category_field.queryset.filter(
                author=self.request.user,
                transaction_type__in=[
                    category_constants.ALL,
                    category_constants.INCOME,
                ],
            )
        )

        default_expenditures_category_field = form.fields[
            "default_expenditures_category"
        ]
        default_expenditures_category_field.queryset = (
            default_expenditures_category_field.queryset.filter(
                author=self.request.user,
                transaction_type__in=[
                    category_constants.ALL,
                    category_constants.EXPENDITURE,
                ],
            )
        )

        default_account_field = form.fields["default_account"]
        default_account_field.queryset = default_account_field.queryset.filter(
            is_active=True, owner=self.request.user
        )

        base_currency_field = form.fields["base_currency"]
        base_currency_field.queryset = base_currency_field.queryset.filter(
            author=self.request.user
        )

        return form

    def form_valid(self, form):
        form.instance.user = self.request.user
        self.object = form.save()
        return HttpResponseRedirect(self.get_success_url())


class SettingsViewSet(viewsets.ModelViewSet):
    serializer_class = serializers.SettingsSerializer
    http_method_names = ("get", "put", "patch")

    def get_permissions(self):
        permission_classes = super().get_permissions()
        permission_classes.append(permissions.IsAuthenticated())
        return permission_classes

    def get_queryset(self):
        # drf-spectacular introspects views with an anonymous user.
        if getattr(self, "swagger_fake_view", False):
            return models.Settings.objects.none()
        return models.Settings.objects.filter(user=self.request.user)
