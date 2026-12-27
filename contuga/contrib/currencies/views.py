from datetime import timedelta

from django.contrib.auth import mixins
from django.http import HttpResponseRedirect
from django.urls import reverse_lazy
from django.utils import formats, timezone
from django.views import generic
from rest_framework import permissions, viewsets

from contuga import views
from contuga.mixins import OnlyAuthoredByCurrentUserMixin

from . import filters, forms, models, rates, serializers


def format_rate(rate):
    return formats.number_format(format(models.round_rate(rate), "f"))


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


class ExchangeRateListView(mixins.LoginRequiredMixin, generic.ListView):
    model = models.ExchangeRate
    paginate_by = 20


def default_base_currency(user, currencies):
    base = user.settings.base_currency
    if base:
        return next(currency for currency in currencies if currency.key == str(base.pk))
    return currencies[0]


class RatesOnDateView(mixins.LoginRequiredMixin, generic.TemplateView):
    template_name = "currencies/rates_on_date.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        used, unused = rates.get_currency_choices(user)
        currencies = used + unused
        context["has_currencies"] = len(currencies) > 1
        if not context["has_currencies"]:
            return context

        form = forms.RatesOnDateForm(
            used,
            unused,
            self.request.GET
            or {
                "base_currency": default_base_currency(user, currencies).key,
                "date": timezone.localdate(),
            },
        )
        context["form"] = form
        if form.is_valid():
            base = form.cleaned_data["base_currency"]
            day = form.cleaned_data["date"]
            others = [currency for currency in currencies if currency != base]
            quotes = rates.get_quotes_on(base, others, day)
            context["base_currency"] = base
            context["date"] = day
            context["rows"] = [
                {
                    "currency": currency,
                    "rate": format_rate(quote.rate),
                    "inverse": format_rate(1 / quote.rate),
                    "date": quote.date,
                }
                for currency in others
                if (quote := quotes[currency.key])
            ]
            own = rates.get_own_currencies(user)
            context["missing"] = [
                currency
                for currency in others
                if currency in own and not quotes[currency.key]
            ]
        return context


class RateChartView(mixins.LoginRequiredMixin, generic.TemplateView):
    template_name = "currencies/rate_chart.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        used, others = rates.get_currency_choices(user)
        context["has_currencies"] = len(used) + len(others) > 1
        if not context["has_currencies"]:
            return context

        form = forms.RateChartForm(
            used, others, self.request.GET or self.get_default_data(user, used, others)
        )
        context["form"] = form
        if form.is_valid():
            self.add_series(context, **form.cleaned_data)
        return context

    def get_default_data(self, user, used, others):
        """The currencies of the user's accounts over the last year; without
        such, the user's other currencies or simply the first ones."""
        own = rates.get_own_currencies(user)
        base = default_base_currency(user, own or others)
        choices = (
            [currency.key for currency in used],
            [currency.key for currency in own],
            [currency.key for currency in others],
        )
        selected = next(
            keys
            for keys in (
                [key for key in choice if key != base.key] for choice in choices
            )
            if keys
        )
        today = timezone.localdate()
        return {
            "base_currency": base.key,
            "currencies": selected[: forms.MAX_CHART_CURRENCIES],
            "start_date": today - timedelta(days=365),
            "end_date": today,
        }

    def add_series(self, context, base_currency, currencies, start_date, end_date):
        series = rates.get_quote_series(base_currency, currencies, start_date, end_date)
        rows = []
        chart = []
        missing = []
        for color, currency in enumerate(currencies, 1):
            points = series[currency.key]
            if not points:
                missing.append(currency)
                continue

            values = [rate for _day, rate in points]
            changes = [(rate / values[0] - 1) * 100 for rate in values]
            rows.append(
                {
                    "currency": currency,
                    "color": color,
                    "first_date": points[0][0],
                    "first": format_rate(values[0]),
                    "last_date": points[-1][0],
                    "last": format_rate(values[-1]),
                    "lowest": format_rate(min(values)),
                    "highest": format_rate(max(values)),
                    # Not -0.00 for a change that rounds to nothing.
                    "change": round(changes[-1], 2) + 0,
                }
            )
            chart.append(
                {
                    "label": currency.representation,
                    "color": color,
                    "points": [
                        {
                            "date": day.isoformat(),
                            "rate": float(rate),
                            "change": float(change),
                        }
                        for (day, rate), change in zip(points, changes)
                    ],
                }
            )

        context["base_currency"] = base_currency
        context["rows"] = rows
        context["missing"] = missing
        context["chart"] = chart
        # A line needs two points.
        context["has_chart"] = any(len(line["points"]) > 1 for line in chart)


class ExchangeRateViewSet(viewsets.ReadOnlyModelViewSet):
    """What each currency was worth in euro, according to BNB."""

    serializer_class = serializers.ExchangeRateSerializer
    permission_classes = (permissions.IsAuthenticated,)
    queryset = models.ExchangeRate.objects.all()
