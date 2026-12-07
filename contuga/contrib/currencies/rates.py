from decimal import Decimal

from django.db.models import Q

from .models import ExchangeRate


def get_rates_to(user, base_currency, on_date):
    """How much one unit of each of the user's currencies is worth in
    base_currency, from the latest rate on or before on_date. A rate entered
    the other way round counts as its inverse. Currencies without a rate are
    missing from the result."""
    rates = (
        ExchangeRate.objects.filter(author=user, date__lte=on_date)
        .filter(Q(from_currency=base_currency) | Q(to_currency=base_currency))
        .order_by("-date", "-updated_at")
        .values("from_currency", "to_currency", "rate")
    )

    result = {base_currency.pk: Decimal("1")}
    for rate in rates:
        if rate["to_currency"] == base_currency.pk:
            result.setdefault(rate["from_currency"], rate["rate"])
        else:
            result.setdefault(rate["to_currency"], 1 / rate["rate"])

    return result
