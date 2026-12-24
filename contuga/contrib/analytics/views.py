from decimal import Decimal

from django.contrib.auth import mixins
from django.core.signing import BadSignature
from django.http import Http404, JsonResponse
from django.utils.formats import number_format
from django.utils.translation import gettext as _
from django.views.generic.base import TemplateView, View
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from contuga.contrib.ai.exceptions import AIError
from contuga.contrib.pages import constants as page_constants
from contuga.contrib.pages.models import Page
from contuga.contrib.receipts.parsing import error_payload

from . import api_parameters, constants, export
from . import summary as period_summary
from . import utils
from .ask import services as ask_services
from .ask import text as ask_text
from .ask.query import CannotAnswer
from .forms import ReportsFilterForm
from .serializers import (
    OverviewSerializer,
    RecurringPaymentsSerializer,
    ReportsListSerializer,
)
from .utils import overview as overview_utils
from .utils import recurring


def generate_filtered_reports(user, form):
    category = form.cleaned_data.get("category")

    return utils.generate_reports(
        user=user,
        report_unit=form.cleaned_data.get("report_unit"),
        start_date=form.cleaned_data.get("start_date"),
        end_date=form.cleaned_data.get("end_date"),
        grouping=constants.CATEGORIES if category else constants.ACCOUNTS,
        category=category,
    )


def generate_filtered_overview(user, form, sections=overview_utils.SECTIONS):
    return utils.generate_overview(
        user=user,
        sections=sections,
        report_unit=form.cleaned_data.get("report_unit"),
        start_date=form.cleaned_data.get("start_date"),
        end_date=form.cleaned_data.get("end_date"),
    )


def percent_change(current, previous):
    if not previous:
        return None
    return ((current - previous) / abs(previous) * 100).quantize(Decimal("0.1"))


def format_number(value, decimals):
    return number_format(value, decimal_pos=decimals, force_grouping=True)


def overview_card(label, value, change, format_change, higher_is_better):
    if not change:
        tone = "secondary"
    elif (change > 0) == higher_is_better:
        tone = "success"
    else:
        tone = "danger"

    if change is None:
        change_text = None
    elif change > 0:
        change_text = f"▲ +{format_change(change)}"
    elif change < 0:
        change_text = f"▼ {format_change(change)}"
    else:
        change_text = format_change(change)

    return {"label": label, "value": value, "change": change_text, "tone": tone}


def overview_cards(summary):
    previous = summary["previous"]
    currency = summary["currency"]["code"] or summary["currency"]["name"]

    def money(value):
        return f"{format_number(value, 2)} {currency}"

    def percent(value):
        return f"{format_number(value, 1)}%"

    def percentage_points(value):
        # Translators: short for percentage points
        unit = _("pp")
        return f"{format_number(value, 1)} {unit}"

    savings_rate = summary["savings_rate"]
    savings_rate_change = None
    if savings_rate is not None and previous["savings_rate"] is not None:
        savings_rate_change = savings_rate - previous["savings_rate"]

    return {
        "currency": summary["currency"],
        "summary": summary,
        "cards": [
            overview_card(
                _("Income"),
                money(summary["income"]),
                percent_change(summary["income"], previous["income"]),
                percent,
                higher_is_better=True,
            ),
            overview_card(
                _("Expenditures"),
                money(summary["expenditures"]),
                percent_change(summary["expenditures"], previous["expenditures"]),
                percent,
                higher_is_better=False,
            ),
            overview_card(
                _("Net"),
                money(summary["net"]),
                summary["net"] - previous["net"],
                money,
                higher_is_better=True,
            ),
            overview_card(
                _("Savings rate"),
                None if savings_rate is None else percent(savings_rate),
                savings_rate_change,
                percentage_points,
                higher_is_better=True,
            ),
        ],
    }


def converted_cards(converted):
    currency = converted["currency"]["code"] or converted["currency"]["name"]
    net_worth = {
        "label": _("Net worth"),
        "value": f"{format_number(converted['net_worth'], 2)} {currency}",
        "change": None,
        "tone": "secondary",
    }
    return overview_cards(converted)["cards"] + [net_worth]


OVERVIEW_TAB = "overview"
SPENDING_TAB = "spending"
ACCOUNTS_TAB = "accounts"
LARGEST_TAB = "largest"
RECURRING_TAB = "recurring"
ASK_TAB = "ask"

TAB_SECTIONS = {
    OVERVIEW_TAB: frozenset({overview_utils.BUDGETS, overview_utils.CONVERTED}),
    SPENDING_TAB: frozenset({overview_utils.SPENDING, overview_utils.TAGS}),
    ACCOUNTS_TAB: frozenset(),
    LARGEST_TAB: frozenset({overview_utils.LARGEST}),
    # Recurring payments come from their own query, not the overview.
    RECURRING_TAB: None,
    # Nothing is calculated until a question is asked.
    ASK_TAB: None,
}


def recurring_payments(user, end_date):
    frequencies = {
        recurring.WEEKLY: _("Weekly"),
        recurring.MONTHLY: _("Monthly"),
        recurring.QUARTERLY: _("Quarterly"),
        recurring.YEARLY: _("Yearly"),
    }
    result = recurring.find_recurring_payments(user, end_date)
    for payment in result["payments"]:
        payment["frequency_label"] = frequencies[payment["frequency"]]
    return result


class AnalyticsView(mixins.LoginRequiredMixin, TemplateView):
    template_name = "analytics/analytics.html"

    def render_to_response(self, context, **response_kwargs):
        if self.request.GET.get("export") == "csv":
            if context["tab"] == LARGEST_TAB and "overview" in context:
                return export.largest_expenditures(context["overview"])
            if context["tab"] == RECURRING_TAB:
                return export.recurring_payments(context["recurring"])
        return super().render_to_response(context, **response_kwargs)

    def get_tab(self):
        tab = self.request.GET.get("tab")
        return tab if tab in TAB_SECTIONS else OVERVIEW_TAB

    def get_tabs(self, active):
        labels = {
            OVERVIEW_TAB: _("Overview"),
            SPENDING_TAB: _("Spending"),
            ACCOUNTS_TAB: _("Accounts"),
            LARGEST_TAB: _("Largest expenditures"),
            RECURRING_TAB: _("Recurring"),
            ASK_TAB: _("Ask"),
        }
        query = self.request.GET.copy()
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

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        user = self.request.user
        tab = self.get_tab()

        if self.request.GET:
            form_data = self.request.GET.copy()
            # The select has no blank choice, so show the default when it's missing.
            form_data["report_unit"] = form_data.get("report_unit") or constants.MONTHS
            form = ReportsFilterForm(user, form_data)
        else:
            form = ReportsFilterForm(user)

        # Only the Accounts tab reports on a category.
        valid = form.is_valid()
        category = form.cleaned_data.get("category") if valid else None
        reports = None
        overview = None

        if tab == ACCOUNTS_TAB:
            if valid:
                reports = generate_filtered_reports(user, form)
            else:
                reports = utils.generate_reports(user=user)

        if tab == RECURRING_TAB:
            end_date = form.cleaned_data.get("end_date") if valid else None
            context["recurring"] = recurring_payments(user, end_date)
        elif tab == ASK_TAB:
            context["ask_enabled"] = period_summary.is_enabled(user)
            context["ask_max_length"] = ask_services.MAX_QUESTION_LENGTH
            context["ask_examples"] = [
                _("How much did I spend each month this year?"),
                _("What share of my spending is each category?"),
                _("Compare my spending by category with last year"),
                _("What were my ten largest expenditures this year?"),
            ]
        elif not (tab == ACCOUNTS_TAB and category):
            sections = TAB_SECTIONS[tab]
            if valid:
                overview = generate_filtered_overview(user, form, sections)
            else:
                overview = utils.generate_overview(user=user, sections=sections)

        if reports:
            context["reports"] = reports

        if overview and overview["currencies"]:
            total_balances = utils.get_total_balances(reports or [])
            for summary in overview["currencies"]:
                currency = summary["currency"]
                summary["total_balance"] = total_balances.get(
                    (currency["code"], currency["name"])
                )

            context["overview"] = overview
            context["overview_cards"] = [
                overview_cards(summary) for summary in overview["currencies"]
            ]
            if overview["converted"]:
                context["converted_cards"] = converted_cards(overview["converted"])

        if tab == RECURRING_TAB:
            context["has_data"] = bool(context["recurring"]["payments"])
        elif tab == ACCOUNTS_TAB:
            context["has_data"] = bool(reports)
        elif tab == ASK_TAB:
            context["has_data"] = True
        else:
            context["has_data"] = "overview" in context
        if tab in (LARGEST_TAB, RECURRING_TAB):
            query = self.request.GET.copy()
            query["tab"] = tab
            query["export"] = "csv"
            context["export_url"] = f"?{query.urlencode()}"
        if tab == OVERVIEW_TAB and "overview" in context:
            context["summary_enabled"] = period_summary.is_enabled(user)
        context["tab"] = tab
        context["tabs"] = self.get_tabs(tab)
        context["form"] = form
        context["page"] = Page.objects.filter(
            type=page_constants.ANALYTICS_TYPE
        ).first()

        return context


class SummaryView(mixins.LoginRequiredMixin, View):
    """The AI provider's description of the period the filters choose."""

    http_method_names = ["post"]

    def post(self, request):
        if not request.user.settings.analytics_ai:
            raise Http404

        form = ReportsFilterForm(request.user, request.POST)
        if not form.is_valid():
            return JsonResponse({"message": _("The filters are invalid.")}, status=400)
        overview = generate_filtered_overview(
            request.user, form, frozenset({overview_utils.SPENDING})
        )
        if not overview["currencies"]:
            return JsonResponse({"message": _("No data")}, status=400)
        try:
            text = period_summary.write(request.user, overview)
        except AIError as error:
            status, body = error_payload(error)
            return JsonResponse(body, status=status)
        return JsonResponse({"summary": text})


class AskView(mixins.LoginRequiredMixin, View):
    """Charts and tables that answer a question about the user's transactions."""

    http_method_names = ["post"]

    def post(self, request):
        if not request.user.settings.analytics_ai:
            raise Http404

        question = " ".join(request.POST.get("question", "").split())
        if not question:
            return JsonResponse({"message": _("Enter a question.")}, status=400)
        if len(question) > ask_services.MAX_QUESTION_LENGTH:
            return JsonResponse({"message": _("The question is too long.")}, status=400)
        try:
            answer = ask_services.ask(request.user, question)
        except CannotAnswer as reason:
            return JsonResponse({"answers": [], "message": str(reason)})
        except AIError as error:
            status, body = error_payload(error)
            return JsonResponse(body, status=status)
        return JsonResponse(answer)


class AskTextView(mixins.LoginRequiredMixin, View):
    """Puts an answer into words. Separate from AskView, so that the charts
    don't wait for it and stay when it fails."""

    http_method_names = ["post"]

    def post(self, request):
        if not request.user.settings.analytics_ai:
            raise Http404

        try:
            text = ask_text.write(request.user, request.POST.get("figures", ""))
        except BadSignature:
            return JsonResponse({"message": _("Ask the question again.")}, status=400)
        except AIError as error:
            status, body = error_payload(error)
            return JsonResponse(body, status=status)
        return JsonResponse({"text": text})


class AnalyticsViewSet(viewsets.ViewSet):
    serializer_class = ReportsListSerializer
    permission_classes = (permissions.IsAuthenticated,)

    @extend_schema(
        parameters=[
            api_parameters.REPORT_UNIT,
            api_parameters.START_DATE,
            api_parameters.END_DATE,
            api_parameters.CATEGORY,
        ]
    )
    def list(self, request):
        user = request.user

        if request.query_params:
            form = ReportsFilterForm(user, request.query_params)

            if not form.is_valid():
                return Response(form.errors, status=status.HTTP_400_BAD_REQUEST)

            reports = generate_filtered_reports(user, form)
        else:
            reports = utils.generate_reports(user=user)

        serializer = ReportsListSerializer(
            instance={
                "count": len(reports),
                "next": None,
                "previous": None,
                "results": reports,
            },
            context={"request": request},
        )

        return Response(serializer.data)

    @extend_schema(
        parameters=[
            api_parameters.REPORT_UNIT,
            api_parameters.START_DATE,
            api_parameters.END_DATE,
        ],
        responses=OverviewSerializer,
    )
    @action(detail=False)
    def overview(self, request):
        """Income, spending and spending by category per currency, compared
        with the period of the same length right before."""
        form = ReportsFilterForm(request.user, request.query_params)

        if not form.is_valid():
            return Response(form.errors, status=status.HTTP_400_BAD_REQUEST)

        overview = generate_filtered_overview(request.user, form)

        return Response(OverviewSerializer(overview).data)

    @extend_schema(
        parameters=[api_parameters.END_DATE],
        responses=RecurringPaymentsSerializer,
    )
    @action(detail=False)
    def recurring(self, request):
        """Payments that repeat weekly, monthly, quarterly or yearly with a
        similar amount, found in the 13 months up to the end date."""
        form = ReportsFilterForm(request.user, request.query_params)

        if not form.is_valid():
            return Response(form.errors, status=status.HTTP_400_BAD_REQUEST)

        payments = recurring.find_recurring_payments(
            request.user, form.cleaned_data.get("end_date")
        )

        return Response(RecurringPaymentsSerializer(payments).data)
