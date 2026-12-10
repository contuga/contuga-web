import re
from collections import Counter, defaultdict
from decimal import Decimal
from statistics import median

from dateutil.relativedelta import relativedelta
from django.utils import timezone

from contuga.contrib.transactions.constants import EXPENDITURE
from contuga.contrib.transactions.models import Transaction

from .aggregates import NOT_TRANSFER

WEEKLY = "weekly"
MONTHLY = "monthly"
QUARTERLY = "quarterly"
YEARLY = "yearly"

# (name, shortest and longest interval in days, one period, periods per month)
FREQUENCIES = (
    (WEEKLY, 6, 8, relativedelta(weeks=1), Decimal(52) / 12),
    (MONTHLY, 26, 35, relativedelta(months=1), Decimal(1)),
    (QUARTERLY, 85, 97, relativedelta(months=3), Decimal(1) / 3),
    (YEARLY, 355, 375, relativedelta(years=1), Decimal(1) / 12),
)

# Long enough to see a yearly payment twice.
LOOKBACK = relativedelta(months=13)
MIN_OCCURRENCES = 3
# The lookback can't hold three yearly payments, so two are enough for those.
MIN_YEARLY_OCCURRENCES = 2
AMOUNT_TOLERANCE = Decimal("0.2")
CENT = Decimal("0.01")


def find_recurring_payments(user, end_date=None):
    """Expenditures that repeat at a regular interval with a similar amount
    and are still going at end_date. Detection is deliberately conservative:
    missing a recurring payment is better than listing noise."""
    end_date = end_date or timezone.localdate()
    start_date = end_date - LOOKBACK

    rows = (
        Transaction.objects.filter(
            author=user,
            account__is_active=True,
            type=EXPENDITURE,
            date__gte=start_date,
            date__lte=end_date,
        )
        .filter(NOT_TRANSFER)
        .exclude(description="")
        .values(
            "pk",
            "date",
            "amount",
            "description",
            "category__name",
            "account__currency__pk",
            "account__currency__code",
            "account__currency__name",
        )
        .order_by("date", "created_at")
    )

    groups = defaultdict(list)
    for row in rows:
        key = normalize(row["description"])
        if key:
            groups[(key, row["account__currency__pk"])].append(row)

    payments = [
        payment
        for group in groups.values()
        if (payment := detect_payment(group, end_date))
    ]
    payments.sort(
        key=lambda payment: (-payment["monthly_amount"], payment["description"])
    )

    totals = {}
    for payment in payments:
        total = totals.setdefault(
            (payment["currency"]["code"], payment["currency"]["name"]),
            {"currency": payment["currency"], "monthly_amount": Decimal("0")},
        )
        total["monthly_amount"] += payment["monthly_amount"]

    return {
        "start_date": start_date,
        "end_date": end_date,
        "payments": payments,
        "totals": [totals[key] for key in sorted(totals, key=_sort_key)],
    }


def normalize(description):
    """Lower case without digits or punctuation, so "Netflix 12/2025" and
    "NETFLIX 01/2026" fall into one group."""
    return " ".join(re.sub(r"[\W\d_]+", " ", description.lower()).split())


def detect_payment(rows, end_date):
    if len(rows) < MIN_YEARLY_OCCURRENCES:
        return None

    dates = [row["date"] for row in rows]
    intervals = [(later - earlier).days for earlier, later in zip(dates, dates[1:])]
    typical_interval = median(intervals)

    frequency = next((f for f in FREQUENCIES if f[1] <= typical_interval <= f[2]), None)
    if frequency is None:
        return None
    name, shortest, longest, period, periods_per_month = frequency

    if name != YEARLY and len(rows) < MIN_OCCURRENCES:
        return None

    if not _mostly(shortest <= interval <= longest for interval in intervals):
        return None

    amounts = [row["amount"] for row in rows]
    typical_amount = median(amounts)
    tolerance = typical_amount * AMOUNT_TOLERANCE
    if not _mostly(abs(amount - typical_amount) <= tolerance for amount in amounts):
        return None

    last = rows[-1]
    # Not seen for one and a half periods: the payment has probably ended.
    if (end_date - last["date"]).days * 2 > typical_interval * 3:
        return None

    categories = Counter(row["category__name"] for row in rows if row["category__name"])

    return {
        "description": last["description"],
        "category": categories.most_common(1)[0][0] if categories else None,
        "currency": {
            "code": last["account__currency__code"],
            "name": last["account__currency__name"],
        },
        "frequency": name,
        "amount": typical_amount.quantize(CENT),
        "monthly_amount": (typical_amount * periods_per_month).quantize(CENT),
        "occurrences": len(rows),
        "last_date": last["date"],
        "next_date": last["date"] + period,
        "last_transaction": last["pk"],
    }


def _mostly(checks):
    """At least two thirds of the checks pass."""
    checks = list(checks)
    return sum(checks) * 3 >= len(checks) * 2


def _sort_key(currency_key):
    code, name = currency_key
    return (code or "", name or "")
