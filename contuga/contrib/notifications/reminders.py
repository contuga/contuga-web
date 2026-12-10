from datetime import timedelta

from django.utils import timezone

from contuga.contrib.analytics.utils import recurring
from contuga.contrib.budgets import utils as budget_utils

from .models import BUDGET_NEARLY_SPENT, BUDGET_OVER, PAYMENT_DUE, Notification

# How far ahead a recurring payment counts as due.
DUE_WITHIN = timedelta(days=3)

BUDGET_KINDS = {
    budget_utils.NEARLY_SPENT: BUDGET_NEARLY_SPENT,
    budget_utils.OVER: BUDGET_OVER,
}


def create_reminders(user, today=None):
    """Notices for budgets nearly spent or over this month, and recurring
    payments due in the next few days. Safe to run any number of times:
    each notice is created once. Returns the new ones."""
    today = today or timezone.localdate()
    month_start = today.replace(day=1)
    candidates = []

    for budget in budget_utils.get_budget_status(user, month_start, today):
        kind = BUDGET_KINDS.get(budget["status"])
        if kind is None:
            continue
        candidates.append(
            Notification(
                user=user,
                kind=kind,
                key=f"{budget['pk']}:{month_start:%Y-%m}",
                data={
                    "category": budget["category"]["name"],
                    "currency": _currency(budget["currency"]),
                    "spent": _money(budget["spent"]),
                    "amount": _money(budget["amount"]),
                    "ratio": str(budget["ratio"]),
                    "month": month_start.isoformat(),
                },
            )
        )

    for payment in recurring.find_recurring_payments(user, today)["payments"]:
        if not today <= payment["next_date"] <= today + DUE_WITHIN:
            continue
        currency = _currency(payment["currency"])
        candidates.append(
            Notification(
                user=user,
                kind=PAYMENT_DUE,
                key=(
                    f"{recurring.normalize(payment['description'])}:{currency}:"
                    f"{payment['next_date'].isoformat()}"
                ),
                data={
                    "description": payment["description"],
                    "currency": currency,
                    "amount": _money(payment["amount"]),
                    "due": payment["next_date"].isoformat(),
                },
            )
        )

    existing = set(
        Notification.objects.filter(
            user=user, key__in=[notice.key for notice in candidates]
        ).values_list("kind", "key")
    )
    new = [notice for notice in candidates if (notice.kind, notice.key) not in existing]
    # A concurrent run (cron and a page view) may have just created one.
    Notification.objects.bulk_create(new, ignore_conflicts=True)
    return new


def _currency(currency):
    return currency["code"] or currency["name"]


def _money(amount):
    # Sums can come back without decimals on some databases.
    return f"{amount:.2f}"
