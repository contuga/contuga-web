"""Where each currency's balance is heading by the end of the month."""

import calendar
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Min

from contuga.contrib.accounts.models import Account
from contuga.contrib.analytics.utils import recurring
from contuga.contrib.analytics.utils.aggregates import NOT_TRANSFER
from contuga.contrib.transactions.constants import EXPENDITURE
from contuga.contrib.transactions.models import Transaction

SPENDING_DAYS = 90
# Fewer days of history than this make the average too unreliable to use.
MIN_HISTORY_DAYS = 14
CENT = Decimal("0.01")
PERIODS = {frequency[0]: frequency[3] for frequency in recurring.FREQUENCIES}


def currency_key(code, name):
    return (code or "", name or "")


def build_forecast(user, today, payments, budgets):
    """Per currency: today's balance, minus the recurring payments still
    due this month, minus the usual daily spending for the days left.
    Income still to come isn't known, so it isn't counted.

    payments are find_recurring_payments' payments; budgets are
    get_budget_status' rows for this month."""
    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    days_left = (month_end - today).days

    balances = {}
    for account in Account.objects.active(owner=user).select_related("currency"):
        key = currency_key(account.currency.code, account.currency.name)
        row = balances.setdefault(
            key, {"currency": account.currency, "balance": Decimal("0")}
        )
        row["balance"] += account.balance

    due = defaultdict(list)
    for payment in payments:
        key = currency_key(payment["currency"]["code"], payment["currency"]["name"])
        for date in due_dates(payment, today, month_end):
            due[key].append({**payment, "due_date": date})

    spending = daily_spending(user, today, payments)

    forecasts = []
    for key in sorted(balances):
        row = balances[key]
        payments_due = sorted(due[key], key=lambda payment: payment["due_date"])
        recurring_total = sum((p["amount"] for p in payments_due), Decimal("0"))
        daily = spending.get(key)
        usual_spending = (daily * days_left).quantize(CENT) if daily else Decimal("0")
        forecast = row["balance"] - recurring_total - usual_spending
        forecasts.append(
            {
                "currency": row["currency"],
                "balance": row["balance"],
                "payments": payments_due,
                "recurring": recurring_total,
                "daily_spending": daily,
                "usual_spending": usual_spending,
                "forecast": forecast,
                "below_zero": forecast < 0,
            }
        )

    return {
        "month_end": month_end,
        "days_left": days_left,
        "currencies": forecasts,
        "budgets": budgets_on_course_to_overspend(budgets, today, month_end),
    }


def due_dates(payment, today, month_end):
    """The dates a payment is expected between now and the end of the
    month. One that was due earlier this month but hasn't come yet still
    counts, once."""
    period = PERIODS[payment["frequency"]]
    date = payment["next_date"]
    dates = []
    if date < today.replace(day=1):
        return dates
    while date <= month_end:
        dates.append(date)
        date += period
    return dates


def daily_spending(user, today, payments):
    """The average spent per day over the last 90 days, in each currency,
    leaving out transfers and the recurring payments, which are counted on
    their own. None for a currency with less than two weeks of history."""
    start = today - timedelta(days=SPENDING_DAYS - 1)
    recurring_keys = {
        (
            recurring.normalize(payment["description"]),
            currency_key(payment["currency"]["code"], payment["currency"]["name"]),
        )
        for payment in payments
    }
    in_active_accounts = Transaction.objects.filter(
        author=user, account__is_active=True, date__lte=today
    )
    currency_fields = ("account__currency__code", "account__currency__name")

    # History counts from the first transaction of any kind.
    first_dates = {
        currency_key(
            row["account__currency__code"], row["account__currency__name"]
        ): row["first_date"]
        for row in in_active_accounts.values(*currency_fields)
        .annotate(first_date=Min("date"))
        .order_by()
    }

    totals = defaultdict(Decimal)
    spending = in_active_accounts.filter(type=EXPENDITURE, date__gte=start).filter(
        NOT_TRANSFER
    )
    for row in spending.values("amount", "description", *currency_fields):
        key = currency_key(
            row["account__currency__code"], row["account__currency__name"]
        )
        if (recurring.normalize(row["description"]), key) not in recurring_keys:
            totals[key] += row["amount"]

    averages = {}
    for key, first_date in first_dates.items():
        days = min(SPENDING_DAYS, (today - first_date).days + 1)
        if days < MIN_HISTORY_DAYS:
            averages[key] = None
        else:
            averages[key] = (totals[key] / days).quantize(CENT)
    return averages


def budgets_on_course_to_overspend(budgets, today, month_end):
    """Budgets not over yet that will be at this month's pace so far."""
    days_gone = today.day
    days_in_month = month_end.day
    result = []
    for budget in budgets:
        if budget["spent"] > budget["amount"] or not budget["spent"]:
            continue
        projected = (budget["spent"] / days_gone * days_in_month).quantize(CENT)
        if projected > budget["amount"]:
            result.append({**budget, "projected": projected})
    return result
