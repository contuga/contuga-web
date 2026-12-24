from decimal import Decimal

from django.db.models import DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce

from contuga.contrib.transactions.constants import EXPENDITURE, INCOME

# A transfer is an expenditure and an income linked by expenditure_counterpart.
# It moves money between the user's accounts, so it isn't income or spending.
# Neither is a trade: it swaps an investment account's cash for shares.
NOT_TRANSFER = Q(
    expenditure_counterpart__isnull=True,
    income_counterpart__isnull=True,
    trade__isnull=True,
)


def sum_amount(condition, field="amount"):
    return Coalesce(
        Sum(field, filter=condition),
        Value(Decimal("0.00")),
        output_field=DecimalField(),
    )


def income():
    return sum_amount(Q(type=INCOME) & NOT_TRANSFER)


def expenditures():
    return sum_amount(Q(type=EXPENDITURE) & NOT_TRANSFER)


def balance_change(prefix="", **filters):
    """Everything in minus everything out, transfers included."""
    filters = {f"{prefix}{key}": value for key, value in filters.items()}
    field = f"{prefix}amount"

    return sum_amount(Q(**{f"{prefix}type": INCOME}, **filters), field) - sum_amount(
        Q(**{f"{prefix}type": EXPENDITURE}, **filters), field
    )
