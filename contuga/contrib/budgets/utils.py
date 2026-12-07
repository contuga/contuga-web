from decimal import Decimal

from django.db.models import F, Q

from contuga.contrib.analytics.utils.aggregates import sum_amount
from contuga.contrib.transactions.constants import EXPENDITURE

from .models import Budget

ON_TRACK = "on_track"
NEARLY_SPENT = "nearly_spent"
OVER = "over"

NEARLY_SPENT_FROM = Decimal("0.8")


def get_budget_status(user, start_date, end_date):
    """Each of the user's budgets with what was spent against it from
    start_date to end_date. Spending follows the analytics rules: only
    expenditures in active accounts of the budget's currency, no transfers."""
    spent = sum_amount(
        Q(
            category__transactions__type=EXPENDITURE,
            category__transactions__author=user,
            category__transactions__date__gte=start_date,
            category__transactions__date__lte=end_date,
            category__transactions__account__is_active=True,
            category__transactions__account__currency=F("currency"),
            category__transactions__expenditure_counterpart__isnull=True,
            category__transactions__income_counterpart__isnull=True,
        ),
        field="category__transactions__amount",
    )

    rows = (
        Budget.objects.filter(author=user)
        .values(
            "pk",
            "amount",
            "category__pk",
            "category__name",
            "currency__pk",
            "currency__code",
            "currency__name",
        )
        .annotate(spent=spent)
        .order_by("category__name", "currency__name")
    )

    return [budget_status(row) for row in rows]


def budget_status(row):
    amount, spent = row["amount"], row["spent"]
    ratio = (spent / amount * 100).quantize(Decimal("0.1"))

    if spent > amount:
        status = OVER
    elif spent >= amount * NEARLY_SPENT_FROM:
        status = NEARLY_SPENT
    else:
        status = ON_TRACK

    return {
        "pk": row["pk"],
        "category": {"pk": row["category__pk"], "name": row["category__name"]},
        "currency": {
            "pk": row["currency__pk"],
            "code": row["currency__code"],
            "name": row["currency__name"],
        },
        "amount": amount,
        "spent": spent,
        "remaining": amount - spent,
        "overspent": max(spent - amount, Decimal("0")),
        "ratio": ratio,
        "status": status,
    }
