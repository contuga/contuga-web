from decimal import Decimal

from contuga.contrib.accounts.models import Account
from contuga.contrib.currencies.rates import get_rates_to
from contuga.contrib.settings.models import Settings

from .aggregates import balance_change
from .common_utils import summarize

CENT = Decimal("0.01")


def get_converted_totals(user, currencies, end_date):
    """The overview's per-currency totals and the user's net worth, converted
    into the base currency with the rates on end_date. Both periods use the
    same rates, so the comparison doesn't move with exchange rates. Currencies
    without a rate are left out and listed in missing_rates."""
    base = Settings.objects.select_related("base_currency").get(user=user)
    base = base.base_currency
    if base is None:
        return None

    balances = (
        Account.objects.active(owner=user)
        .values("currency__pk", "currency__code", "currency__name")
        .annotate(balance=balance_change(prefix="transactions__", date__lte=end_date))
        .order_by("currency__code", "currency__name")
    )
    involved = {summary["currency"]["pk"] for summary in currencies} | {
        row["currency__pk"] for row in balances
    }
    if involved <= {base.pk}:
        return None

    rates = get_rates_to(user, base, end_date)
    missing = {}

    def convert(amount, currency):
        rate = rates.get(currency["pk"])
        if rate is None:
            missing[currency["pk"]] = {
                "code": currency["code"],
                "name": currency["name"],
            }
            return Decimal("0")
        return amount * rate

    def total(get_amount):
        return sum(
            (
                convert(get_amount(summary), summary["currency"])
                for summary in currencies
            ),
            Decimal("0"),
        ).quantize(CENT)

    net_worth = sum(
        (
            convert(
                row["balance"],
                {
                    "pk": row["currency__pk"],
                    "code": row["currency__code"],
                    "name": row["currency__name"],
                },
            )
            for row in balances
        ),
        Decimal("0"),
    ).quantize(CENT)

    return {
        "currency": {"code": base.code, "name": base.name},
        **summarize(
            total(lambda summary: summary["income"]),
            total(lambda summary: summary["expenditures"]),
        ),
        "previous": summarize(
            total(lambda summary: summary["previous"]["income"]),
            total(lambda summary: summary["previous"]["expenditures"]),
        ),
        "net_worth": net_worth,
        "missing_rates": sorted(
            missing.values(),
            key=lambda currency: (currency["code"] or "", currency["name"] or ""),
        ),
    }
