from django.contrib.auth import mixins
from django.http import HttpResponseRedirect
from django.urls import reverse_lazy
from django.views import generic
from rest_framework import permissions, viewsets

from contuga import views
from contuga.mixins import OnlyAuthoredByCurrentUserMixin

from . import filters, forms, models, serializers


class CurrencyCreateView(mixins.LoginRequiredMixin, generic.CreateView):
    model = models.Currency
    fields = ("name", "code", "nominal")

    def form_valid(self, form):
        form.instance.author = self.request.user
        self.object = form.save()
        return HttpResponseRedirect(self.get_success_url())


class CurrencyListView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, views.FilteredListView
):
    model = models.Currency
    paginate_by = 20
    filterset_class = filters.CurrencyFilterSet

    def get_queryset(self):
        return super().get_queryset()


class CurrencyDetailView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.DetailView
):
    model = models.Currency


class CurrencyUpdateView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.UpdateView
):
    model = models.Currency
    fields = ("name", "code", "nominal")
    template_name = "currencies/currency_update_form.html"

    def form_valid(self, form):
        form.instance.author = self.request.user
        self.object = form.save()
        return HttpResponseRedirect(self.get_success_url())


class CurrencyDeleteView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.DeleteView
):
    model = models.Currency
    success_url = reverse_lazy("currencies:list")


class CurrencyViewSet(viewsets.ModelViewSet):
    serializer_class = serializers.CurrencySerializer
    http_method_names = ("get", "post", "put", "patch", "delete")

    def get_permissions(self):
        permission_classes = super().get_permissions()
        permission_classes.append(permissions.IsAuthenticated())
        return permission_classes

    def get_queryset(self):
        # drf-spectacular introspects views with an anonymous user.
        if getattr(self, "swagger_fake_view", False):
            return models.Currency.objects.none()
        return models.Currency.objects.filter(author=self.request.user)

    def perform_create(self, serializer):
        serializer.save(author=self.request.user)


class ExchangeRateFormMixin:
    model = models.ExchangeRate
    form_class = forms.ExchangeRateForm
    success_url = reverse_lazy("currencies:rates")

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}


class ExchangeRateListView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.ListView
):
    model = models.ExchangeRate
    paginate_by = 20

    def get_queryset(self):
        return super().get_queryset().select_related("from_currency", "to_currency")


class ExchangeRateCreateView(
    mixins.LoginRequiredMixin, ExchangeRateFormMixin, generic.CreateView
):
    pass


class ExchangeRateUpdateView(
    OnlyAuthoredByCurrentUserMixin,
    mixins.LoginRequiredMixin,
    ExchangeRateFormMixin,
    generic.UpdateView,
):
    pass


class ExchangeRateDeleteView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.DeleteView
):
    model = models.ExchangeRate
    success_url = reverse_lazy("currencies:rates")


class ExchangeRateViewSet(viewsets.ModelViewSet):
    serializer_class = serializers.ExchangeRateSerializer
    permission_classes = (permissions.IsAuthenticated,)
    http_method_names = ("get", "post", "put", "patch", "delete")

    def get_queryset(self):
        # drf-spectacular introspects views with an anonymous user.
        if getattr(self, "swagger_fake_view", False):
            return models.ExchangeRate.objects.none()
        return models.ExchangeRate.objects.filter(
            author=self.request.user
        ).select_related("from_currency", "to_currency")

    def perform_create(self, serializer):
        serializer.save(author=self.request.user)
