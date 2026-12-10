from decimal import Decimal

from django.db.models import Q

from .models import ExchangeRate


def get_rates_to(user, base_currency, on_date):
    """How much one unit of each of the user's currencies is worth in
    base_currency, from the latest rate on or before on_date. A rate entered
    the other way round counts as its inverse. Currencies without a rate are
    missing from the result."""
    return get_rate_history(user, base_currency, [on_date])[on_date]


def get_rate_history(user, base_currency, dates, before_first_rate=False):
    """get_rates_to for many dates, in one query: {date: {currency_pk: rate}}.

    With before_first_rate, a currency with no rate yet on a date uses its
    earliest rate instead of being missing, so a history doesn't stay empty
    until old rates are entered."""
    rates = [
        (rate["date"], *_value_in_base(rate, base_currency))
        for rate in ExchangeRate.objects.filter(author=user)
        .filter(Q(from_currency=base_currency) | Q(to_currency=base_currency))
        .order_by("date", "updated_at")
        .values("date", "from_currency", "to_currency", "rate")
    ]

    earliest = {}
    if before_first_rate:
        for _, currency, value in rates:
            earliest.setdefault(currency, value)

    history = {}
    current = {}
    position = 0
    for day in sorted(dates):
        while position < len(rates) and rates[position][0] <= day:
            _, currency, value = rates[position]
            current[currency] = value
            position += 1
        history[day] = {**earliest, **current, base_currency.pk: Decimal("1")}

    return history


def _value_in_base(rate, base_currency):
    """The currency a rate converts and its value in base_currency."""
    if rate["to_currency"] == base_currency.pk:
        return rate["from_currency"], rate["rate"]
    return rate["to_currency"], 1 / rate["rate"]
