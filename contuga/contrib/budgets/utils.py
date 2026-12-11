from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.db.models import F, Q
from django.db.models.functions import TruncMonth
from django.utils import timezone

from contuga.contrib.analytics.utils.aggregates import NOT_TRANSFER, sum_amount
from contuga.contrib.transactions.constants import EXPENDITURE
from contuga.contrib.transactions.models import Transaction

from .models import Budget

ON_TRACK = "on_track"
NEARLY_SPENT = "nearly_spent"
OVER = "over"
STATUSES = [ON_TRACK, NEARLY_SPENT, OVER]

NEARLY_SPENT_FROM = Decimal("0.8")
HISTORY_MONTHS = 6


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
        "ratio": ratio(spent, amount),
        "status": classify(spent, amount),
    }


def ratio(spent, amount):
    return (spent / amount * 100).quantize(Decimal("0.1"))


def classify(spent, amount):
    if spent > amount:
        return OVER
    if spent >= amount * NEARLY_SPENT_FROM:
        return NEARLY_SPENT
    return ON_TRACK


def get_budget_history(user, months=HISTORY_MONTHS, today=None):
    """{budget_pk: {"months": [...], "kept": n, "finished": m}}: what was
    spent against each budget in each of the last months, oldest first, the
    current month last and still running. Past months are measured against
    today's amount, as budget amounts aren't kept per month. "kept" counts
    the finished months that weren't over."""
    today = today or timezone.localdate()
    first_month = today.replace(day=1) - relativedelta(months=months - 1)
    month_starts = [
        first_month + relativedelta(months=index) for index in range(months)
    ]

    spending = {
        (row["category"], row["account__currency"], row["month"]): row["spent"]
        for row in Transaction.objects.filter(
            NOT_TRANSFER,
            author=user,
            type=EXPENDITURE,
            account__is_active=True,
            date__gte=first_month,
            date__lte=today,
        )
        .annotate(month=TruncMonth("date"))
        .values("category", "account__currency", "month")
        .annotate(spent=sum_amount(Q()))
        .order_by()
    }

    history = {}
    for budget in Budget.objects.filter(author=user).values(
        "pk", "amount", "category", "currency"
    ):
        entries = []
        for month in month_starts:
            spent = spending.get(
                (budget["category"], budget["currency"], month), Decimal("0")
            )
            entries.append(
                {
                    "month": month,
                    "spent": spent,
                    "ratio": ratio(spent, budget["amount"]),
                    "status": classify(spent, budget["amount"]),
                }
            )
        finished = entries[:-1]
        history[budget["pk"]] = {
            "months": entries,
            "kept": sum(entry["status"] != OVER for entry in finished),
            "finished": len(finished),
        }

    return history
