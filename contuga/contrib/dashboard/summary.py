from datetime import timedelta

from dateutil.relativedelta import relativedelta
from django.db.models.functions import TruncMonth
from django.utils import timezone

from contuga.contrib.analytics import constants as analytics_constants
from contuga.contrib.analytics.utils import overview as overview_utils
from contuga.contrib.analytics.utils import recurring
from contuga.contrib.analytics.utils.conversion import (
    get_balance_history,
    get_converted_totals,
)
from contuga.contrib.budgets.utils import get_budget_status
from contuga.contrib.goals.models import Goal
from contuga.contrib.transactions.models import Transaction

from .forecast import build_forecast

DUE_WITHIN = timedelta(days=7)
TREND_MONTHS = 6
RECENT_TRANSACTIONS = 5


def build_summary(user, today=None):
    """Everything the dashboard shows, from the analytics, budgets and
    recurring payments code."""
    today = today or timezone.localdate()
    month_start = today.replace(day=1)

    # Month to date, against the same days of last month.
    month = overview_utils.generate_overview(
        user,
        start_date=month_start,
        end_date=today,
        report_unit=analytics_constants.MONTHS,
        sections=frozenset({overview_utils.CONVERTED}),
    )

    trend_periods = overview_utils.get_periods(
        month_start - relativedelta(months=TREND_MONTHS - 1),
        today,
        analytics_constants.MONTHS,
    )
    net_worth = get_converted_totals(
        user,
        [],
        trend_periods,
        today,
        TruncMonth,
        only_with_other_currencies=False,
    )
    balances = None
    if net_worth is None:
        # No base currency: show the balance in each currency instead.
        balances = [
            {"currency": currency["currency"], "balance": currency["balances"][-1]}
            for currency in get_balance_history(
                user, [month_start], today, TruncMonth
            ).values()
        ]

    # Every budget, also in currencies without spending this month.
    budgets = sorted(
        get_budget_status(user, month_start, today),
        key=lambda budget: -budget["ratio"],
    )

    payments = recurring.find_recurring_payments(user, today)["payments"]
    due = sorted(
        (payment for payment in payments if payment["next_date"] <= today + DUE_WITHIN),
        key=lambda payment: payment["next_date"],
    )

    recent = list(
        Transaction.objects.filter(author=user)
        .select_related("account__currency", "category")
        .order_by("-date", "-created_at")[:RECENT_TRANSACTIONS]
    )

    return {
        "today": today,
        "month": month,
        "net_worth": net_worth,
        "balances": balances,
        "budgets": budgets,
        "goals": list(
            Goal.objects.filter(author=user).select_related("account__currency")
        ),
        "due": due,
        "forecast": build_forecast(user, today, payments, budgets),
        "recent": recent,
    }
