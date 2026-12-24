from collections import defaultdict
from decimal import Decimal

from dateutil.relativedelta import relativedelta

from contuga.contrib.currencies.rates import get_rate_history
from contuga.contrib.investments.models import Snapshot
from contuga.contrib.settings.models import Settings
from contuga.contrib.transactions.models import Transaction

from .aggregates import balance_change
from .common_utils import summarize

CENT = Decimal("0.01")
CURRENCY_FIELDS = (
    "account__currency__pk",
    "account__currency__code",
    "account__currency__name",
)


def get_converted_totals(
    user, currencies, periods, end_date, truncClass, only_with_other_currencies=True
):
    """The overview's per-currency totals and the user's net worth, converted
    into the base currency, plus the net worth at the end of each period.

    The totals use the rates on end_date for both periods, so the comparison
    doesn't move with exchange rates. Each point of the history uses the rates
    at its own end. Before a currency's first rate, its earliest rate is used.
    Currencies without any rate are left out and listed in missing_rates.

    By default there's nothing to convert when everything is in the base
    currency, so it returns None then."""
    base = Settings.objects.select_related("base_currency").get(user=user)
    base = base.base_currency
    if base is None:
        return None

    # Each period ends the day before the next one starts; the last at end_date.
    period_ends = [following - relativedelta(days=1) for following in periods[1:]] + [
        end_date
    ]
    balances = get_balance_history(user, periods, end_date, truncClass)
    involved = {summary["currency"]["pk"] for summary in currencies} | set(balances)
    if only_with_other_currencies and involved <= {base.pk}:
        return None

    rates = get_rate_history(user, base, period_ends, before_first_rate=True)
    missing = {}

    def convert(amount, currency, day=end_date):
        rate = rates[day].get(currency["pk"])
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

    def net_worth(index):
        return sum(
            (
                convert(row["balances"][index], row["currency"], period_ends[index])
                for row in balances.values()
            ),
            Decimal("0"),
        ).quantize(CENT)

    history = [
        {"period": period, "amount": net_worth(index)}
        for index, period in enumerate(periods)
    ]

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
        "net_worth": history[-1]["amount"],
        "net_worth_history": history,
        "missing_rates": sorted(
            missing.values(),
            key=lambda currency: (currency["code"] or "", currency["name"] or ""),
        ),
    }


def get_balance_history(user, periods, end_date, truncClass):
    """{currency_pk: {"currency": ..., "balances": [one per period]}}: the
    total balance of the user's active accounts in each currency at the end
    of each period, transfers included. One query over all-time changes,
    summed up period by period."""
    rows = (
        Transaction.objects.filter(
            account__owner=user, account__is_active=True, date__lte=end_date
        )
        .annotate(period=truncClass("date"))
        .values(*CURRENCY_FIELDS, "period")
        .annotate(change=balance_change())
        .order_by("period")
    )

    changes = {}
    for row in rows:
        currency = changes.setdefault(
            row["account__currency__pk"],
            {
                "currency": {
                    "pk": row["account__currency__pk"],
                    "code": row["account__currency__code"],
                    "name": row["account__currency__name"],
                },
                "changes": [],
            },
        )
        currency["changes"].append((row["period"], row["change"]))

    history = {}
    for pk, currency in changes.items():
        balance, position, balances = Decimal("0"), 0, []
        for period in periods:
            # Changes before the first period make up the opening balance.
            while (
                position < len(currency["changes"])
                and currency["changes"][position][0] <= period
            ):
                balance += currency["changes"][position][1]
                position += 1
            balances.append(balance)
        history[pk] = {"currency": currency["currency"], "balances": balances}

    add_holdings(user, history, periods, end_date)
    return history


def add_holdings(user, history, periods, end_date):
    """Adds what the user's portfolios hold, at market value, to the balances
    in each portfolio's currency: the value minus the cash, which is already
    in the investment accounts. Each period uses the portfolio's last daily
    snapshot up to its end; before the first one there's nothing."""
    ends = [following - relativedelta(days=1) for following in periods[1:]] + [end_date]
    snapshots = defaultdict(list)
    for snapshot in Snapshot.objects.filter(
        portfolio__owner=user, portfolio__currency__isnull=False, date__lte=end_date
    ).values(
        "portfolio",
        "date",
        "total",
        "cash",
        "portfolio__currency__pk",
        "portfolio__currency__code",
        "portfolio__currency__name",
    ):
        snapshots[snapshot["portfolio"]].append(snapshot)

    for days in snapshots.values():
        currency = {
            "pk": days[0]["portfolio__currency__pk"],
            "code": days[0]["portfolio__currency__code"],
            "name": days[0]["portfolio__currency__name"],
        }
        row = history.setdefault(
            currency["pk"],
            {"currency": currency, "balances": [Decimal("0")] * len(periods)},
        )
        position, held = 0, Decimal("0")
        for index, end in enumerate(ends):
            while position < len(days) and days[position]["date"] <= end:
                held = days[position]["total"] - days[position]["cash"]
                position += 1
            row["balances"][index] += held
