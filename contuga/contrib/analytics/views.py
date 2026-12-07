from decimal import Decimal

from django.contrib.auth import mixins
from django.utils.formats import number_format
from django.utils.translation import gettext as _
from django.views.generic.base import TemplateView
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from contuga.contrib.pages import constants as page_constants
from contuga.contrib.pages.models import Page

from . import api_parameters, constants, utils
from .forms import ReportsFilterForm
from .serializers import OverviewSerializer, ReportsListSerializer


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


def generate_filtered_overview(user, form):
    return utils.generate_overview(
        user=user,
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


class AnalyticsView(mixins.LoginRequiredMixin, TemplateView):
    template_name = "analytics/analytics.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        user = self.request.user

        if self.request.GET:
            form_data = self.request.GET.copy()
            # The select has no blank choice, so show the default when it's missing.
            form_data["report_unit"] = form_data.get("report_unit") or constants.MONTHS
            form = ReportsFilterForm(user, form_data)
        else:
            form = ReportsFilterForm(user)

        if form.is_valid():
            reports = generate_filtered_reports(user, form)
            category = form.cleaned_data.get("category")
            overview = None if category else generate_filtered_overview(user, form)
        else:
            reports = utils.generate_reports(user=user)
            overview = utils.generate_overview(user=user)

        if reports:
            context["reports"] = reports

        if overview and overview["currencies"]:
            total_balances = utils.get_total_balances(reports)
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

        context["form"] = form
        context["page"] = Page.objects.filter(
            type=page_constants.ANALYTICS_TYPE
        ).first()

        return context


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
