"""Investment analytics over the user's trades, payments and holdings, in one
currency: the base currency, else the first portfolio's. What the old
investments app offered as admin actions, as data for charts and tables."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from contuga.contrib.settings.models import Settings

from . import constants, positions
from .conversion import Converter
from .models import Holding, Payment, Portfolio, Trade

DAYS = "days"
MONTHS = "months"
QUARTERS = "quarters"
YEARS = "years"

UNIT_CHOICES = (
    (DAYS, gettext_lazy("Days")),
    (MONTHS, gettext_lazy("Months")),
    (QUARTERS, gettext_lazy("Quarters")),
    (YEARS, gettext_lazy("Years")),
)
STEPS = {
    DAYS: relativedelta(days=1),
    MONTHS: relativedelta(months=1),
    QUARTERS: relativedelta(months=3),
    YEARS: relativedelta(years=1),
}
# A chart of days over years would be unreadable and slow.
MAX_PERIODS = 400
CENT = Decimal("0.01")
NO_SECTOR = "none"


def period_start(day, unit):
    if unit == DAYS:
        return day
    if unit == MONTHS:
        return day.replace(day=1)
    if unit == QUARTERS:
        return date(day.year, (day.month - 1) // 3 * 3 + 1, 1)
    return date(day.year, 1, 1)


def period_label(start, unit):
    if unit == DAYS:
        return start.isoformat()
    if unit == MONTHS:
        return start.strftime("%Y-%m")
    if unit == QUARTERS:
        return f"{start.year} Q{(start.month - 1) // 3 + 1}"
    return str(start.year)


def get_periods(first, last, unit):
    """Every period from first's to last's, so gaps show as zero."""
    current, end = period_start(first, unit), period_start(last, unit)
    periods = []
    while current <= end and len(periods) < MAX_PERIODS:
        periods.append(current)
        current += STEPS[unit]
    return periods


@dataclass
class Filters:
    start_date: date = None
    end_date: date = None
    unit: str = MONTHS
    portfolio: Portfolio = None
    instrument: object = None
    # A sector's number, NO_SECTOR, or None for all.
    sector: object = None
    tag: object = None
    # True: instruments held now; False: those no longer held.
    held: bool = None


def filter_instruments(queryset, filters, prefix):
    if filters.instrument:
        queryset = queryset.filter(**{prefix: filters.instrument})
    if filters.sector == NO_SECTOR:
        queryset = queryset.filter(**{f"{prefix}__sector__isnull": True})
    elif filters.sector is not None:
        queryset = queryset.filter(**{f"{prefix}__sector": filters.sector})
    if filters.tag:
        queryset = queryset.filter(**{f"{prefix}__tags": filters.tag})
    if filters.held is not None:
        queryset = queryset.filter(**{f"{prefix}__holdings__isnull": not filters.held})
    # Joins through tags and holdings can repeat rows.
    return queryset.distinct() if filters.tag or filters.held else queryset


def in_range(queryset, filters, field):
    if filters.start_date:
        queryset = queryset.filter(**{f"{field}__date__gte": filters.start_date})
    if filters.end_date:
        queryset = queryset.filter(**{f"{field}__date__lte": filters.end_date})
    return queryset


class Report:
    def __init__(self, user, filters, today=None):
        self.user = user
        self.filters = filters
        self.today = today or timezone.localdate()
        settings = Settings.objects.select_related("base_currency").get(user=user)
        self.dividend_tax_rate = settings.dividend_tax_rate
        self.sale_tax_rate = settings.sale_tax_rate
        portfolios = Portfolio.objects.filter(owner=user)
        if filters.portfolio:
            portfolios = portfolios.filter(pk=filters.portfolio.pk)
        self.currency = settings.base_currency or next(
            (
                portfolio.currency
                for portfolio in portfolios.select_related("currency")
                if portfolio.currency
            ),
            None,
        )

        trades = filter_instruments(
            Trade.objects.filter(portfolio__in=portfolios), filters, "instrument"
        ).select_related("instrument")
        # Results come from the whole history: a sale's cost may be older
        # than the dates asked for.
        self.results = positions.realised(trades)
        self.trades = list(in_range(trades, filters, "executed_at"))
        for trade in self.trades:
            trade.day = timezone.localdate(trade.executed_at)
            trade.result = self.results.get(trade.pk)

        payments = Payment.objects.filter(portfolio__in=portfolios)
        if (
            filters.instrument
            or filters.sector
            or filters.tag
            or filters.held is not None
        ):
            payments = filter_instruments(payments, filters, "instrument")
        self.payments = list(
            in_range(payments, filters, "paid_at").select_related("instrument")
        )
        for payment in self.payments:
            payment.day = timezone.localdate(payment.paid_at)

        self.holdings = list(
            filter_instruments(
                Holding.objects.filter(portfolio__in=portfolios), filters, "instrument"
            ).select_related("instrument")
        )

        days = [self.today]
        days += [trade.day for trade in self.trades]
        days += [payment.day for payment in self.payments]
        self.convert = Converter(user, self.currency, days)
        # Reports for taxes use only rates published by the day.
        self.exact = Converter(user, self.currency, days, exact=True)

    @property
    def currency_code(self):
        return self.convert.code

    @property
    def missing_rates(self):
        return sorted(self.convert.missing | self.exact.missing)

    # Charts over time ---------------------------------------------------

    def periods(self, days):
        days = list(days)
        first = self.filters.start_date or (min(days) if days else self.today)
        last = self.filters.end_date or (max(days) if days else self.today)
        return get_periods(first, last, self.filters.unit)

    def series(self, items, periods, amount=None):
        """Sums amount(item) per period, or counts the items without it."""
        index = {start: position for position, start in enumerate(periods)}
        totals = [Decimal(0) if amount else 0] * len(periods)
        for item in items:
            position = index.get(period_start(item.day, self.filters.unit))
            value = amount(item) if amount else 1
            if position is not None and value is not None:
                totals[position] += value
        return [total.quantize(CENT) if amount else total for total in totals]

    def converted(self, item, value):
        return self.convert(value, item.currency_code, item.day)

    def activity(self):
        """Bought and sold, in amounts and in numbers of trades, per period:
        the old invested and closed amounts and opened and closed
        positions."""
        periods = self.periods(trade.day for trade in self.trades)
        buys = [trade for trade in self.trades if trade.is_buy]
        sells = [trade for trade in self.trades if not trade.is_buy]
        return {
            "labels": [period_label(start, self.filters.unit) for start in periods],
            "bought": self.series(buys, periods, lambda t: self.converted(t, t.value)),
            "sold": self.series(sells, periods, lambda t: self.converted(t, t.value)),
            "buys": self.series(buys, periods),
            "sells": self.series(sells, periods),
        }

    def income(self):
        """Dividends per period, stacked by instrument, and interest."""
        periods = self.periods(payment.day for payment in self.payments)
        dividends = defaultdict(list)
        interest = []
        for payment in self.payments:
            if payment.kind == constants.DIVIDEND:
                dividends[payment.instrument].append(payment)
            else:
                interest.append(payment)

        def amount(payment):
            return self.converted(payment, payment.amount)

        by_instrument = [
            {"label": instrument.name, "data": self.series(items, periods, amount)}
            for instrument, items in sorted(
                dividends.items(),
                key=lambda pair: -sum(amount(item) or 0 for item in pair[1]),
            )
        ]
        if interest:
            by_instrument.append(
                {
                    "label": _("Interest"),
                    "data": self.series(interest, periods, amount),
                }
            )
        all_dividends = [item for items in dividends.values() for item in items]
        return {
            "labels": [period_label(start, self.filters.unit) for start in periods],
            "dividends": self.series(all_dividends, periods, amount),
            "interest": self.series(interest, periods, amount),
            "by_instrument": by_instrument,
        }

    # Shares --------------------------------------------------------------

    @staticmethod
    def ranked(totals):
        """[{"label", "value"}], largest first, without nothing."""
        return [
            {"label": str(label), "value": value.quantize(CENT)}
            for label, value in sorted(totals.items(), key=lambda pair: -pair[1])
            if value
        ]

    def sector_label(self, instrument):
        return instrument.get_sector_display() if instrument.sector else _("No sector")

    def allocation(self):
        """What is held now, by market value and by cost."""
        by_instrument, by_sector, cost = (
            defaultdict(Decimal),
            defaultdict(Decimal),
            defaultdict(Decimal),
        )
        companies = defaultdict(set)
        for holding in self.holdings:
            instrument = holding.instrument
            code = instrument.currency_code
            value = self.convert(holding.value, code, self.today)
            spent = self.convert(holding.cost, code, self.today)
            companies[self.sector_label(instrument)].add(instrument.pk)
            if value is not None:
                by_instrument[instrument.name] += value
                by_sector[self.sector_label(instrument)] += value
            if spent is not None:
                cost[instrument.name] += spent
        return {
            "by_instrument": self.ranked(by_instrument),
            "by_sector": self.ranked(by_sector),
            "cost_by_instrument": self.ranked(cost),
            "instruments_by_sector": self.ranked(
                {sector: Decimal(len(pks)) for sector, pks in companies.items()}
            ),
        }

    def shares(self):
        """Buys and payments by instrument and sector: the old "grouped by
        invested amount" and "grouped by received amount" charts."""
        bought, bought_sectors = defaultdict(Decimal), defaultdict(Decimal)
        for trade in self.trades:
            value = self.converted(trade, trade.value)
            if trade.is_buy and value is not None:
                bought[trade.instrument.name] += value
                bought_sectors[self.sector_label(trade.instrument)] += value
        received, received_sectors = defaultdict(Decimal), defaultdict(Decimal)
        for payment in self.payments:
            amount = self.converted(payment, payment.amount)
            if payment.instrument and amount is not None:
                received[payment.instrument.name] += amount
                received_sectors[self.sector_label(payment.instrument)] += amount
        return {
            "bought_by_instrument": self.ranked(bought),
            "bought_by_sector": self.ranked(bought_sectors),
            "received_by_instrument": self.ranked(received),
            "dividends_by_sector": self.ranked(received_sectors),
        }

    # Summaries -----------------------------------------------------------

    def total(self, items, amount):
        values = [amount(item) for item in items]
        return sum((value for value in values if value is not None), Decimal(0))

    def trade_summary(self):
        buys = [trade for trade in self.trades if trade.is_buy]
        sells = [trade for trade in self.trades if not trade.is_buy]
        results = [self.converted(trade, trade.result) for trade in sells]
        profit = sum((value for value in results if value and value > 0), Decimal(0))
        loss = sum((value for value in results if value and value < 0), Decimal(0))
        summary = {
            "bought": self.total(buys, lambda t: self.converted(t, t.value)),
            "sold": self.total(sells, lambda t: self.converted(t, t.value)),
            "profit": profit,
            "loss": loss,
            "result": profit + loss,
            "fees": self.total(self.trades, lambda t: self.converted(t, t.fees)),
            "buys": len(buys),
            "sells": len(sells),
            "instruments": len({trade.instrument_id for trade in self.trades}),
            "unknown_results": sum(1 for trade in sells if trade.result is None),
            "tax_due": None,
            "single": None,
        }
        if self.sale_tax_rate is not None:
            summary["tax_due"] = max(
                summary["result"] * self.sale_tax_rate / 100, Decimal(0)
            )
        if summary["instruments"] == 1:
            # Average prices only mean something for one instrument.
            summary["single"] = {
                "instrument": self.trades[0].instrument,
                "bought_units": sum((trade.quantity for trade in buys), Decimal(0)),
                "sold_units": sum((trade.quantity for trade in sells), Decimal(0)),
                "average_buy_price": average_price(buys),
                "average_sell_price": average_price(sells),
            }
        return summary

    def payment_summary(self):
        dividends = [p for p in self.payments if p.kind == constants.DIVIDEND]
        interest = [p for p in self.payments if p.kind == constants.INTEREST]
        received = self.total(dividends, lambda p: self.converted(p, p.amount))
        withheld = self.total(dividends, lambda p: self.converted(p, p.withheld_tax))
        untaxed = self.total(
            [p for p in dividends if not p.withheld_tax],
            lambda p: self.converted(p, p.amount),
        )
        instruments = len({p.instrument_id for p in dividends})
        known = [p for p in dividends if p.withheld_tax is not None]
        summary = {
            "dividends": received,
            "interest": self.total(interest, lambda p: self.converted(p, p.amount)),
            "withheld": withheld,
            "gross": received + withheld,
            "untaxed": untaxed,
            "count": len(dividends),
            "instruments": instruments,
            "average": received / len(dividends) if dividends else None,
            "per_instrument": received / instruments if instruments else None,
            "payments_per_instrument": (
                Decimal(len(dividends)) / instruments if instruments else None
            ),
            "withheld_rate": None,
            "tax_due": None,
        }
        gross_known = sum((p.amount + p.withheld_tax for p in known), Decimal(0))
        if gross_known:
            withheld_known = sum((p.withheld_tax for p in known), Decimal(0))
            summary["withheld_rate"] = withheld_known / gross_known * 100
        if self.dividend_tax_rate is not None:
            summary["tax_due"] = sum(
                (row["tax_due"] or 0 for row in self.payment_rows()), Decimal(0)
            )
        return summary

    # Reports -------------------------------------------------------------

    def rate(self, code, day):
        return self.exact(Decimal(1), code, day)

    def sale_rows(self):
        """Each sale with its proceeds, cost and result, also in the report's
        currency at the rate of its day. Cost is proceeds less the result."""
        rows = []
        for trade in self.trades:
            if trade.is_buy:
                continue
            rate = self.rate(trade.currency_code, trade.day)
            cost = trade.value - trade.result if trade.result is not None else None
            rows.append(
                {
                    "trade": trade,
                    "date": trade.day,
                    "instrument": trade.instrument,
                    "quantity": trade.quantity,
                    "currency": trade.currency_code,
                    "proceeds": trade.value,
                    "cost": cost,
                    "result": trade.result,
                    "rate": rate,
                    "converted_proceeds": times(trade.value, rate),
                    "converted_cost": times(cost, rate),
                    "converted_result": times(trade.result, rate),
                }
            )
        rows.sort(key=lambda row: (row["date"], row["instrument"].name))
        return rows

    def sales(self):
        rows = self.sale_rows()
        results = [row["converted_result"] for row in rows]
        profit = sum((value for value in results if value and value > 0), Decimal(0))
        loss = sum((value for value in results if value and value < 0), Decimal(0))
        totals = {
            "proceeds": sum(
                (row["converted_proceeds"] or 0 for row in rows), Decimal(0)
            ),
            "cost": sum((row["converted_cost"] or 0 for row in rows), Decimal(0)),
            "profit": profit,
            "loss": loss,
            "result": profit + loss,
            "unknown": sum(1 for value in results if value is None),
            "tax_due": None,
        }
        if self.sale_tax_rate is not None:
            totals["tax_due"] = max(totals["result"] * self.sale_tax_rate / 100, 0)
        return {"rows": rows, "totals": totals}

    def payment_rows(self):
        rows = []
        for payment in sorted(self.payments, key=lambda p: (p.paid_at, p.created_at)):
            rate = self.rate(payment.currency_code, payment.day)
            gross = payment.amount + (payment.withheld_tax or 0)
            converted_gross = times(gross, rate)
            converted_withheld = times(payment.withheld_tax or Decimal(0), rate)
            tax_due = None
            if (
                self.dividend_tax_rate is not None
                and payment.kind == constants.DIVIDEND
                and converted_gross is not None
            ):
                tax_due = max(
                    converted_gross * self.dividend_tax_rate / 100 - converted_withheld,
                    Decimal(0),
                )
            rows.append(
                {
                    "payment": payment,
                    "date": payment.day,
                    "instrument": payment.instrument,
                    "kind": payment.get_kind_display(),
                    "currency": payment.currency_code,
                    "amount": payment.amount,
                    "withheld": payment.withheld_tax,
                    "gross": gross,
                    "rate": rate,
                    "converted_amount": times(payment.amount, rate),
                    "converted_withheld": (
                        converted_withheld if payment.withheld_tax is not None else None
                    ),
                    "converted_gross": converted_gross,
                    "tax_due": tax_due,
                }
            )
        return rows

    def payment_report(self):
        rows = self.payment_rows()

        def total(key):
            return sum((row[key] or 0 for row in rows), Decimal(0))

        return {
            "rows": rows,
            "totals": {
                "amount": total("converted_amount"),
                "withheld": total("converted_withheld"),
                "gross": total("converted_gross"),
                "tax_due": (
                    total("tax_due") if self.dividend_tax_rate is not None else None
                ),
                "unknown": sum(1 for row in rows if row["rate"] is None),
            },
        }


def times(amount, rate):
    if amount is None or rate is None:
        return None
    return (amount * rate).quantize(CENT)


def average_price(trades):
    quantity = sum((trade.quantity for trade in trades), Decimal(0))
    if not quantity:
        return None
    return (
        sum((trade.quantity * trade.price for trade in trades), Decimal(0)) / quantity
    )
