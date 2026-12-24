"""What the portfolio pages show."""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from . import constants, positions
from .conversion import Converter

RECENT = 10


def holdings(portfolio, today=None):
    """The holdings, each with its value in the portfolio's currency and its
    share of the total, largest first. Holdings without an exchange rate have
    neither."""
    today = today or timezone.localdate()
    convert = Converter(portfolio.owner, portfolio.currency, [today])
    rows = [
        {
            "holding": holding,
            "value": convert(holding.value, holding.instrument.currency_code, today),
        }
        for holding in portfolio.holdings.select_related("instrument")
    ]
    total = sum(row["value"] for row in rows if row["value"] is not None)
    for row in rows:
        row["share"] = (
            row["value"] / total * 100 if row["value"] is not None and total else None
        )
    rows.sort(key=lambda row: (row["value"] is None, -(row["value"] or 0)))
    return {"rows": rows, "total": total, "missing_rates": sorted(convert.missing)}


def by_currency(pairs):
    """[(amount, code)] -> [{"currency": code, "amount": sum}], by code."""
    totals = defaultdict(Decimal)
    for amount, code in pairs:
        if amount is not None:
            totals[code] += amount
    return [{"currency": code, "amount": totals[code]} for code in sorted(totals)]


def build(portfolio):
    trades = list(portfolio.trades.select_related("instrument", "portfolio"))
    realised = positions.realised(trades)
    payments = portfolio.payments.order_by().values("kind", "currency_code")
    income = {
        kind: [
            {"currency": row["currency_code"], "amount": row["total"]}
            for row in payments.filter(kind=kind).annotate(total=Sum("amount"))
        ]
        for kind in (constants.DIVIDEND, constants.INTEREST)
    }
    return {
        "holdings": holdings(portfolio),
        "realised": by_currency(
            (realised[trade.pk], trade.currency_code)
            for trade in trades
            if trade.pk in realised
        ),
        "unknown_realised": sum(1 for amount in realised.values() if amount is None),
        "dividends": income[constants.DIVIDEND],
        "interest": income[constants.INTEREST],
        "accounts": portfolio.accounts.select_related("currency"),
        "trades": trades[:RECENT],
        "trade_count": len(trades),
        "payments": portfolio.payments.select_related("instrument", "portfolio")[
            :RECENT
        ],
        "snapshots": [
            {"date": snapshot.date.isoformat(), "total": str(snapshot.total)}
            for snapshot in portfolio.snapshots.all()
        ],
    }
