from datetime import timedelta
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.db.models import F, Q, Window
from django.db.models.functions import RowNumber

# A module import: budgets.utils imports analytics.utils.aggregates.
from contuga.contrib.budgets import utils as budget_utils
from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.contrib.transactions.models import Transaction

from .. import constants
from .aggregates import NOT_TRANSFER, sum_amount
from .common_utils import get_date_limits, summarize
from .conversion import get_converted_totals
from .reports import REPORTS

# The pk comes last so that grouped rows stay ordered by code and name.
CURRENCY_FIELDS = (
    "account__currency__code",
    "account__currency__name",
    "account__currency__pk",
)
SPENDING = "spending"
TAGS = "tags"
LARGEST = "largest"
BUDGETS = "budgets"
CONVERTED = "converted"
SECTIONS = frozenset({SPENDING, TAGS, LARGEST, BUDGETS, CONVERTED})

TREND_CATEGORIES = 5
LARGEST_EXPENDITURES = 10


def generate_overview(
    user, start_date=None, end_date=None, report_unit=None, sections=SECTIONS
):
    """The totals per currency always run. sections picks which of the rest
    to compute; the others come back empty."""
    report_unit = report_unit or constants.MONTHS
    start_date, end_date = get_date_limits(
        start_date, end_date, report_unit, REPORTS[report_unit]
    )
    previous_start_date, previous_end_date = get_previous_period(
        start_date, end_date, report_unit
    )

    transactions = Transaction.objects.filter(
        author=user, account__is_active=True
    ).filter(NOT_TRANSFER)

    totals = get_totals(
        transactions.filter(date__gte=previous_start_date, date__lte=end_date),
        current=Q(date__gte=start_date),
        previous=Q(date__lte=previous_end_date),
    )
    expenditures = transactions.filter(
        type=EXPENDITURE, date__gte=start_date, date__lte=end_date
    )
    spending, tags, largest, budgets = {}, {}, {}, {}
    if SPENDING in sections:
        spending = get_category_spending(
            expenditures,
            periods=get_periods(start_date, end_date, report_unit),
            truncClass=REPORTS[report_unit]["truncClass"],
        )
    if TAGS in sections:
        tags = get_tag_spending(expenditures)
    if LARGEST in sections:
        largest = get_largest_expenditures(expenditures)
    budget_month = end_date.replace(day=1)
    if BUDGETS in sections:
        budgets = get_budgets(user, budget_month, end_date)

    currencies = [
        {
            **summary,
            **spending.get(key, empty_spending(start_date, end_date, report_unit)),
            "tags": tags.get(key, []),
            "largest_expenditures": largest.get(key, []),
            "budgets": budgets.get(key, []),
        }
        for key, summary in totals.items()
    ]

    return {
        "report_unit": report_unit,
        "budget_month": budget_month,
        "period": {"start_date": start_date, "end_date": end_date},
        "previous_period": {
            "start_date": previous_start_date,
            "end_date": previous_end_date,
        },
        "currencies": currencies,
        "converted": (
            get_converted_totals(
                user,
                currencies,
                periods=get_periods(start_date, end_date, report_unit),
                end_date=end_date,
                truncClass=REPORTS[report_unit]["truncClass"],
            )
            if CONVERTED in sections
            else None
        ),
    }


def get_previous_period(start_date, end_date, report_unit):
    """The same stretch of time, right before the period."""
    if report_unit == constants.MONTHS:
        months = (end_date.year - start_date.year) * 12
        months += end_date.month - start_date.month + 1
        return (
            start_date - relativedelta(months=months),
            end_date - relativedelta(months=months),
        )

    previous_end_date = start_date - timedelta(days=1)
    return previous_end_date - (end_date - start_date), previous_end_date


def get_totals(transactions, current, previous):
    rows = (
        transactions.values(*CURRENCY_FIELDS)
        .annotate(
            income=sum_amount(Q(type=INCOME) & current),
            expenditures=sum_amount(Q(type=EXPENDITURE) & current),
            previous_income=sum_amount(Q(type=INCOME) & previous),
            previous_expenditures=sum_amount(Q(type=EXPENDITURE) & previous),
        )
        .order_by(*CURRENCY_FIELDS)
    )

    return {
        currency_key(row): {
            "currency": {
                "pk": row["account__currency__pk"],
                "code": row["account__currency__code"],
                "name": row["account__currency__name"],
            },
            **summarize(row["income"], row["expenditures"]),
            "previous": summarize(row["previous_income"], row["previous_expenditures"]),
        }
        for row in rows
    }


def get_periods(start_date, end_date, report_unit):
    if report_unit == constants.MONTHS:
        period, step = start_date.replace(day=1), relativedelta(months=1)
    else:
        period, step = start_date, relativedelta(days=1)

    periods = []
    while period <= end_date:
        periods.append(period)
        period += step

    return periods


def empty_spending(start_date, end_date, report_unit):
    periods = get_periods(start_date, end_date, report_unit)
    return {
        "categories": [],
        "category_trends": {
            "periods": periods,
            "categories": [],
            "other": [Decimal("0")] * len(periods),
        },
    }


def get_category_spending(expenditures, periods, truncClass):
    """Spending per category, in total and per period. The trends keep the
    largest categories and add up the rest as "other"."""
    rows = (
        expenditures.annotate(period=truncClass("date"))
        .values(*CURRENCY_FIELDS, "category__pk", "category__name", "period")
        .annotate(amount=sum_amount(Q()))
        .order_by()
    )

    by_currency = {}
    for row in rows:
        categories = by_currency.setdefault(currency_key(row), {})
        category = categories.setdefault(
            row["category__pk"],
            {"pk": row["category__pk"], "name": row["category__name"], "periods": {}},
        )
        category["periods"][row["period"]] = row["amount"]

    spending = {}
    for key, categories in by_currency.items():
        totals = sorted(
            (
                {
                    "pk": category["pk"],
                    "name": category["name"],
                    "amount": sum(category["periods"].values()),
                    "periods": category["periods"],
                }
                for category in categories.values()
            ),
            key=lambda category: (-category["amount"], category["name"] or ""),
        )

        top, rest = totals[:TREND_CATEGORIES], totals[TREND_CATEGORIES:]
        spending[key] = {
            "categories": [
                {"pk": c["pk"], "name": c["name"], "amount": c["amount"]}
                for c in totals
            ],
            "category_trends": {
                "periods": periods,
                "categories": [
                    {
                        "pk": c["pk"],
                        "name": c["name"],
                        "amounts": period_amounts([c], periods),
                    }
                    for c in top
                ],
                "other": period_amounts(rest, periods),
            },
        }

    return spending


def period_amounts(categories, periods):
    return [
        sum(
            (category["periods"].get(period, Decimal("0")) for category in categories),
            Decimal("0"),
        )
        for period in periods
    ]


def get_tag_spending(expenditures):
    """A transaction with several tags counts towards each of them."""
    rows = (
        expenditures.filter(tags__isnull=False)
        .values(*CURRENCY_FIELDS, "tags__pk", "tags__name")
        .annotate(amount=sum_amount(Q()))
        .order_by("-amount", "tags__name")
    )

    tags = {}
    for row in rows:
        tags.setdefault(currency_key(row), []).append(
            {"pk": row["tags__pk"], "name": row["tags__name"], "amount": row["amount"]}
        )

    return tags


def get_largest_expenditures(expenditures):
    rows = (
        expenditures.annotate(
            rank=Window(
                RowNumber(),
                partition_by=[F(field) for field in CURRENCY_FIELDS],
                order_by=[F("amount").desc(), F("date").desc()],
            )
        )
        .filter(rank__lte=LARGEST_EXPENDITURES)
        .values(
            *CURRENCY_FIELDS,
            "pk",
            "date",
            "amount",
            "description",
            "category__name",
            "account__name",
        )
        .order_by(*CURRENCY_FIELDS, "rank")
    )

    largest = {}
    for row in rows:
        largest.setdefault(currency_key(row), []).append(
            {
                "pk": row["pk"],
                "date": row["date"],
                "amount": row["amount"],
                "description": row["description"],
                "category": row["category__name"],
                "account": row["account__name"],
            }
        )

    return largest


def currency_key(row):
    return tuple(row[field] for field in CURRENCY_FIELDS)


def get_budgets(user, start_date, end_date):
    budgets = {}
    for budget in budget_utils.get_budget_status(user, start_date, end_date):
        currency = budget["currency"]
        key = (currency["code"], currency["name"], currency["pk"])
        budgets.setdefault(key, []).append(budget)

    return budgets


def get_total_balances(account_reports):
    """The summed balance of each currency's accounts, per period. Only for
    currencies with more than one account, where it differs from the
    account's own line."""
    by_currency = {}
    for account in account_reports:
        key = (account["currency"]["code"], account["currency"]["name"])
        by_currency.setdefault(key, []).append(account["reports"])

    return {
        key: [
            sum((reports[index]["balance"] for reports in accounts), Decimal("0"))
            for index in range(len(accounts[0]))
        ]
        for key, accounts in by_currency.items()
        if len(accounts) > 1
    }
