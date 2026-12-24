import uuid

from django.contrib import messages
from django.contrib.auth import mixins
from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils.http import urlencode
from django.utils.translation import gettext as _
from django.views import generic
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from contuga.contrib.analytics.export import csv_response
from contuga.contrib.receipts.exceptions import ReceiptError
from contuga.contrib.receipts.extractors import is_available

from . import (
    constants,
    forms,
    manual,
    positions,
    reports,
    sectors,
    serializers,
    services,
    summary,
)
from .models import Holding, Instrument, Payment, Portfolio, Trade


class PortfolioListView(mixins.LoginRequiredMixin, generic.ListView):
    template_name = "investments/portfolio_list.html"

    def get_queryset(self):
        return Portfolio.objects.filter(owner=self.request.user).select_related(
            "currency", "trading212"
        )


class PortfolioDetailView(mixins.LoginRequiredMixin, generic.DetailView):
    template_name = "investments/portfolio_detail.html"

    def get_queryset(self):
        return Portfolio.objects.filter(owner=self.request.user).select_related(
            "currency"
        )

    def get_object(self, queryset=None):
        portfolio = super().get_object(queryset)
        if portfolio.is_manual:
            # Its cash moves with the accounts, and prices age by the day.
            manual.update_value(portfolio)
        return portfolio

    def get_context_data(self, **kwargs):
        return super().get_context_data(summary=summary.build(self.object), **kwargs)


class ManualPortfolioMixin(mixins.LoginRequiredMixin):
    """Only the user's own portfolios kept by hand can be changed here."""

    def get_portfolio(self):
        return get_object_or_404(
            Portfolio,
            pk=self.kwargs["portfolio"],
            owner=self.request.user,
            provider=constants.MANUAL,
        )

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.portfolio = self.get_portfolio()
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return super().get_context_data(portfolio=self.portfolio, **kwargs)

    def get_success_url(self):
        return self.portfolio.get_absolute_url()


class PortfolioCreateView(mixins.LoginRequiredMixin, generic.CreateView):
    template_name = "investments/portfolio_form.html"
    form_class = forms.PortfolioForm

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def form_valid(self, form):
        form.instance.owner = self.request.user
        form.instance.provider = constants.MANUAL
        response = super().form_valid(form)
        manual.refresh(self.object)
        return response


class PortfolioUpdateView(mixins.LoginRequiredMixin, generic.UpdateView):
    template_name = "investments/portfolio_form.html"
    form_class = forms.PortfolioForm

    def get_queryset(self):
        return Portfolio.objects.filter(
            owner=self.request.user, provider=constants.MANUAL
        )

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def form_valid(self, form):
        response = super().form_valid(form)
        services.book_trades(self.object)
        services.book_payments(self.object)
        manual.refresh(self.object)
        return response


class PortfolioDeleteView(mixins.LoginRequiredMixin, generic.DeleteView):
    template_name = "investments/portfolio_confirm_delete.html"
    success_url = reverse_lazy("investments:list")

    def get_queryset(self):
        return Portfolio.objects.filter(
            owner=self.request.user, provider=constants.MANUAL
        )


class TradeFormView(ManualPortfolioMixin):
    template_name = "investments/trade_form.html"
    form_class = forms.TradeForm

    def get_queryset(self):
        return self.portfolio.trades.all()

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "portfolio": self.portfolio}

    def form_valid(self, form):
        self.object = form.save()
        messages.success(self.request, _("The trade was saved."))
        return redirect(self.get_success_url())


class TradeCreateView(TradeFormView, generic.CreateView):
    def get_initial(self):
        """Prefilled from a holding's Sell link."""
        initial = super().get_initial()
        query = self.request.GET
        if query.get("side") in dict(constants.SIDE_CHOICES):
            initial["side"] = query["side"]
        instrument = Instrument.objects.filter(
            owner=self.request.user, pk=parse_uuid(query.get("instrument"))
        ).first()
        if instrument:
            initial["instrument"] = instrument
        holding = self.portfolio.holdings.filter(instrument=instrument).first()
        if holding and initial.get("side") == constants.SELL:
            initial["quantity"] = plain(holding.quantity)
            initial["price"] = plain(holding.current_price)
        return initial


class TradeUpdateView(TradeFormView, generic.UpdateView):
    pass


class TradeDeleteView(ManualPortfolioMixin, generic.DeleteView):
    template_name = "investments/trade_confirm_delete.html"

    def get_queryset(self):
        return self.portfolio.trades.select_related("instrument")

    def form_valid(self, form):
        manual.delete_trade(self.get_object())
        messages.success(self.request, _("The trade was deleted."))
        return redirect(self.get_success_url())


class PaymentFormView(ManualPortfolioMixin):
    template_name = "investments/payment_form.html"
    form_class = forms.PaymentForm

    def get_queryset(self):
        return self.portfolio.payments.all()

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "portfolio": self.portfolio}

    def form_valid(self, form):
        self.object = form.save()
        messages.success(self.request, _("The payment was saved."))
        return redirect(self.get_success_url())


class PaymentCreateView(PaymentFormView, generic.CreateView):
    pass


class PaymentUpdateView(PaymentFormView, generic.UpdateView):
    pass


class PaymentDeleteView(ManualPortfolioMixin, generic.DeleteView):
    template_name = "investments/payment_confirm_delete.html"

    def get_queryset(self):
        return self.portfolio.payments.select_related("instrument")

    def form_valid(self, form):
        manual.delete_payment(self.get_object())
        messages.success(self.request, _("The payment was deleted."))
        return redirect(self.get_success_url())


class PricesView(ManualPortfolioMixin, generic.FormView):
    template_name = "investments/prices_form.html"
    form_class = forms.PriceFormSet

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["queryset"] = self.portfolio.holdings.select_related("instrument")
        return kwargs

    def form_valid(self, form):
        form.save()
        manual.update_value(self.portfolio)
        messages.success(self.request, _("The prices were saved."))
        return redirect(self.get_success_url())


def parse_uuid(value):
    try:
        return uuid.UUID(value)
    except (TypeError, ValueError):
        return None


class InstrumentUpdateView(mixins.LoginRequiredMixin, generic.UpdateView):
    template_name = "investments/instrument_form.html"
    form_class = forms.InstrumentForm

    def get_queryset(self):
        return Instrument.objects.filter(owner=self.request.user)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def get_initial(self):
        sector = self.request.GET.get("sector")
        if sector in {str(number) for number, _label in constants.SECTOR_CHOICES}:
            return {"sector": int(sector)}
        return {}

    def get_context_data(self, **kwargs):
        kwargs["suggestions"] = is_available(self.request.user)
        trades = list(self.object.trades.select_related("portfolio"))
        realised = positions.realised(trades)
        for trade in trades:
            trade.result = realised.get(trade.pk)
        return super().get_context_data(
            trades=trades,
            payments=self.object.payments.select_related("portfolio"),
            holdings=self.object.holdings.select_related("portfolio"),
            **kwargs,
        )

    def form_valid(self, form):
        messages.success(self.request, _("The instrument was saved."))
        return super().form_valid(form)

    def get_success_url(self):
        return self.object.get_absolute_url()


class SuggestSectorView(mixins.LoginRequiredMixin, generic.View):
    def post(self, request, pk):
        instrument = get_object_or_404(Instrument, pk=pk, owner=request.user)
        url = instrument.get_absolute_url()
        try:
            sector = sectors.suggest(request.user, [instrument])[instrument]
        except ReceiptError as error:
            messages.error(request, str(error))
            return redirect(url)

        if sector is None:
            messages.info(request, _("No sector fits this instrument."))
            return redirect(url)
        label = dict(constants.SECTOR_CHOICES)[sector]
        messages.info(
            request,
            _("Suggested sector: %(sector)s. Save to keep it.") % {"sector": label},
        )
        return redirect(f"{url}?{urlencode({'sector': sector})}")


SECTORS_PER_PAGE = 25
SECTOR_SUGGESTIONS = "sector_suggestions"


def without_sector(user, page):
    """A page of the user's instruments without a sector, held ones first."""
    instruments = (
        Instrument.objects.filter(owner=user, sector__isnull=True)
        .annotate(
            held=Exists(Holding.objects.filter(instrument=OuterRef("pk"))),
        )
        .order_by("-held", "name", "pk")
    )
    return Paginator(instruments, SECTORS_PER_PAGE).get_page(page)


class SectorsView(mixins.LoginRequiredMixin, generic.FormView):
    """Sectors for the instruments that have none, a page at a time. Suggested
    ones are only filled in: nothing is stored until the form is saved."""

    template_name = "investments/sectors_form.html"
    form_class = forms.SectorFormSet

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        self.page = without_sector(self.request.user, self.request.GET.get("page"))
        if self.request.method == "POST":
            # Not the page: it moves when a sync adds instruments meanwhile.
            kwargs["queryset"] = Instrument.objects.filter(owner=self.request.user)
        else:
            kwargs["queryset"] = self.page.object_list
        return kwargs

    def get_form(self, form_class=None):
        formset = super().get_form(form_class)
        if not formset.is_bound:
            suggestions = self.request.session.get(SECTOR_SUGGESTIONS, {})
            for form in formset:
                sector = suggestions.get(str(form.instance.pk))
                if sector is not None:
                    form.initial["sector"] = sector
        return formset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_obj"] = self.page
        context["suggestions"] = is_available(self.request.user)
        return context

    def form_valid(self, form):
        form.save()
        self.request.session.pop(SECTOR_SUGGESTIONS, None)
        messages.success(self.request, _("The sectors were saved."))
        return redirect(f"{reverse('investments:analytics')}?tab={ALLOCATION_TAB}")


class SuggestSectorsView(mixins.LoginRequiredMixin, generic.View):
    http_method_names = ["post"]

    def post(self, request):
        page = without_sector(request.user, request.POST.get("page"))
        url = f"{reverse('investments:sectors')}?page={page.number}"
        if not page.object_list:
            return redirect(url)
        try:
            suggestions = sectors.suggest(request.user, page.object_list)
        except ReceiptError as error:
            messages.error(request, str(error))
            return redirect(url)

        found = {
            str(instrument.pk): sector
            for instrument, sector in suggestions.items()
            if sector is not None
        }
        request.session[SECTOR_SUGGESTIONS] = found
        messages.info(
            request,
            _("Suggested %(found)s of %(total)s sectors. Check them and save.")
            % {"found": len(found), "total": len(suggestions)},
        )
        return redirect(url)


TRADES_TAB = "trades"
INCOME_TAB = "income"
ALLOCATION_TAB = "allocation"
SALES_TAB = "sales"
PAYMENTS_TAB = "payments"
TABS = (TRADES_TAB, INCOME_TAB, ALLOCATION_TAB, SALES_TAB, PAYMENTS_TAB)


def amount(value):
    return "" if value is None else value


def plain(value):
    """Without the trailing zeros of a precise field: 0.5, not 0.5000000000."""
    return "" if value is None else format(value.normalize(), "f")


def export_sales(report, sales):
    code = report.currency_code
    return csv_response(
        "sales.csv",
        [
            _("Date"),
            _("Instrument"),
            _("Ticker"),
            _("Quantity"),
            _("Currency"),
            _("Proceeds"),
            _("Cost"),
            _("Profit or loss"),
            _("Rate"),
            _("Proceeds in %(currency)s") % {"currency": code},
            _("Cost in %(currency)s") % {"currency": code},
            _("Profit or loss in %(currency)s") % {"currency": code},
        ],
        [
            [
                row["date"].isoformat(),
                row["instrument"].name,
                row["instrument"].ticker,
                plain(row["quantity"]),
                row["currency"],
                row["proceeds"],
                amount(row["cost"]),
                amount(row["result"]),
                plain(row["rate"]),
                amount(row["converted_proceeds"]),
                amount(row["converted_cost"]),
                amount(row["converted_result"]),
            ]
            for row in sales["rows"]
        ],
    )


def export_payments(report, payments):
    code = report.currency_code
    return csv_response(
        "payments.csv",
        [
            _("Date"),
            _("Kind"),
            _("Instrument"),
            _("Ticker"),
            _("Currency"),
            _("Received"),
            _("Withheld tax"),
            _("Gross"),
            _("Rate"),
            _("Received in %(currency)s") % {"currency": code},
            _("Withheld tax in %(currency)s") % {"currency": code},
            _("Gross in %(currency)s") % {"currency": code},
            _("Tax due in %(currency)s") % {"currency": code},
        ],
        [
            [
                row["date"].isoformat(),
                row["kind"],
                row["instrument"].name if row["instrument"] else "",
                row["instrument"].ticker if row["instrument"] else "",
                row["currency"],
                row["amount"],
                amount(row["withheld"]),
                row["gross"],
                plain(row["rate"]),
                amount(row["converted_amount"]),
                amount(row["converted_withheld"]),
                amount(row["converted_gross"]),
                amount(row["tax_due"]),
            ]
            for row in payments["rows"]
        ],
    )


class AnalyticsView(mixins.LoginRequiredMixin, generic.TemplateView):
    template_name = "investments/analytics.html"

    def get_tab(self):
        tab = self.request.GET.get("tab")
        return tab if tab in TABS else TRADES_TAB

    def get_tabs(self, active):
        labels = {
            TRADES_TAB: _("Trades"),
            INCOME_TAB: _("Income"),
            ALLOCATION_TAB: _("Allocation"),
            SALES_TAB: _("Sales report"),
            PAYMENTS_TAB: _("Payments report"),
        }
        query = self.request.GET.copy()
        query.pop("export", None)
        tabs = []
        for tab, label in labels.items():
            query["tab"] = tab
            tabs.append(
                {
                    "label": label,
                    "url": f"?{query.urlencode()}",
                    "active": tab == active,
                }
            )
        return tabs

    def get(self, request, *args, **kwargs):
        user = request.user
        tab = self.get_tab()
        data = None
        if request.GET:
            data = request.GET.copy()
            # The select has no blank choice, so show the default when it's missing.
            data["unit"] = data.get("unit") or reports.MONTHS
        form = forms.AnalyticsFilterForm(user, data)
        report = reports.Report(user, form.filters())
        context = {"tab": tab, "tabs": self.get_tabs(tab), "form": form}

        if tab == TRADES_TAB:
            context["activity"] = report.activity()
            context["trade_summary"] = report.trade_summary()
        elif tab == INCOME_TAB:
            context["income"] = report.income()
            context["payment_summary"] = report.payment_summary()
        elif tab == ALLOCATION_TAB:
            context["allocation"] = report.allocation()
            context["shares"] = report.shares()
            context["missing_sectors"] = Instrument.objects.filter(
                owner=user, sector__isnull=True
            ).exists()
        elif tab == SALES_TAB:
            context["sales"] = report.sales()
            if request.GET.get("export") == "csv":
                return export_sales(report, context["sales"])
        else:
            context["payments"] = report.payment_report()
            if request.GET.get("export") == "csv":
                return export_payments(report, context["payments"])

        if tab in (SALES_TAB, PAYMENTS_TAB):
            query = request.GET.copy()
            query["tab"] = tab
            query["export"] = "csv"
            context["export_url"] = f"?{query.urlencode()}"
        context["report"] = report
        context["has_data"] = bool(report.trades or report.payments or report.holdings)
        return self.render_to_response(self.get_context_data(**context))


# API ---------------------------------------------------------------------


class OwnedViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = (permissions.IsAuthenticated,)
    owner = "portfolio__owner"

    def get_queryset(self):
        # drf-spectacular introspects views with an anonymous user.
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        return self.queryset.filter(**{self.owner: self.request.user})


class PortfolioViewSet(OwnedViewSet):
    """Portfolios with what they hold, as of their last sync."""

    serializer_class = serializers.PortfolioSerializer
    queryset = Portfolio.objects.prefetch_related("accounts", "holdings")
    owner = "owner"


class InstrumentViewSet(OwnedViewSet):
    serializer_class = serializers.InstrumentSerializer
    queryset = Instrument.objects.prefetch_related("tags")
    owner = "owner"


class TradeViewSet(OwnedViewSet):
    """Filled orders, newest first, in the currency of the cash they moved."""

    serializer_class = serializers.TradeSerializer
    queryset = Trade.objects.order_by("-executed_at", "-created_at")


class PaymentViewSet(OwnedViewSet):
    """Dividends and interest, newest first."""

    serializer_class = serializers.PaymentSerializer
    queryset = Payment.objects.order_by("-paid_at", "-created_at")


FILTER_PARAMETERS = [
    OpenApiParameter(
        "unit",
        str,
        description="Group by period. Defaults to months.",
        enum=[value for value, label in reports.UNIT_CHOICES],
    ),
    OpenApiParameter("start_date", OpenApiTypes.DATE),
    OpenApiParameter("end_date", OpenApiTypes.DATE),
    OpenApiParameter("portfolio", OpenApiTypes.UUID),
    OpenApiParameter("instrument", OpenApiTypes.UUID),
    OpenApiParameter(
        "sector",
        str,
        description=f"A GICS sector number, or {reports.NO_SECTOR} for none.",
    ),
    OpenApiParameter("tag", OpenApiTypes.UUID),
    OpenApiParameter(
        "held",
        str,
        description="Only what is held now, or only what was sold out.",
        enum=[forms.AnalyticsFilterForm.HELD, forms.AnalyticsFilterForm.SOLD],
    ),
]


class InvestmentAnalyticsViewSet(viewsets.ViewSet):
    """The analytics page's reports, in the base currency."""

    permission_classes = (permissions.IsAuthenticated,)
    # Only for the browsable API; each action names its own response.
    serializer_class = serializers.ReportSerializer

    def respond(self, request, build, serializer_class):
        form = forms.AnalyticsFilterForm(request.user, request.query_params)
        if not form.is_valid():
            return Response(form.errors, status=status.HTTP_400_BAD_REQUEST)
        report = reports.Report(request.user, form.filters())
        data = build(report)
        # Read last: the conversions above fill it in.
        data.update(
            currency_code=report.currency_code, missing_rates=report.missing_rates
        )
        return Response(serializer_class(data, context={"request": request}).data)

    @extend_schema(
        parameters=FILTER_PARAMETERS, responses=serializers.TradesReportSerializer
    )
    @action(detail=False)
    def trades(self, request):
        """Bought and sold per period, and a summary with results and fees."""
        return self.respond(
            request,
            lambda report: {
                "activity": report.activity(),
                "summary": report.trade_summary(),
            },
            serializers.TradesReportSerializer,
        )

    @extend_schema(
        parameters=FILTER_PARAMETERS, responses=serializers.IncomeReportSerializer
    )
    @action(detail=False)
    def income(self, request):
        """Dividends and interest per period, and a summary."""
        return self.respond(
            request,
            lambda report: {
                "income": report.income(),
                "summary": report.payment_summary(),
            },
            serializers.IncomeReportSerializer,
        )

    @extend_schema(
        parameters=FILTER_PARAMETERS, responses=serializers.AllocationReportSerializer
    )
    @action(detail=False)
    def allocation(self, request):
        """What is held now, and what was bought and received in the period,
        by instrument and by sector."""
        return self.respond(
            request,
            lambda report: {**report.allocation(), **report.shares()},
            serializers.AllocationReportSerializer,
        )

    @extend_schema(
        parameters=FILTER_PARAMETERS, responses=serializers.SalesReportSerializer
    )
    @action(detail=False)
    def sales(self, request):
        """Every sale with its cost and result, converted at the rate of its
        day."""
        return self.respond(
            request, reports.Report.sales, serializers.SalesReportSerializer
        )

    @extend_schema(
        parameters=FILTER_PARAMETERS, responses=serializers.PaymentsReportSerializer
    )
    @action(detail=False)
    def payments(self, request):
        """Every payment with withheld tax and tax due, converted at the rate
        of its day."""
        return self.respond(
            request, reports.Report.payment_report, serializers.PaymentsReportSerializer
        )
