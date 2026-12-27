from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import groupby

from .models import Currency, ExchangeRate
from .names import CURRENCY_NAMES

# What the saved rates are in, so it has none itself.
EURO = "EUR"


def get_rates_to(user, base_currency, on_date):
    """How much one unit of each of the user's currencies is worth in
    base_currency, from the latest rates on or before on_date. Currencies
    without a rate are missing from the result."""
    return get_rate_history(user, base_currency, [on_date])[on_date]


def get_rate_history(user, base_currency, dates, before_first_rate=False):
    """get_rates_to for many dates, in two queries: {date: {currency_pk: rate}}.

    With before_first_rate, a currency with no rate yet on a date uses its
    earliest rate instead of being missing, so a history doesn't stay empty
    until old rates are fetched."""
    dates = sorted(dates)
    if not dates:
        return {}

    codes = {
        pk: code.upper()
        for pk, code in Currency.objects.filter(author=user).values_list("pk", "code")
        if code
    }
    base_code = base_currency.code.upper()
    rows = ExchangeRate.objects.filter(code__in={base_code, *codes.values()})
    if not before_first_rate:
        rows = rows.filter(date__lte=dates[-1])
    rows = list(rows.order_by("date").values_list("date", "code", "rate"))

    in_euro = {EURO: Decimal("1")}
    if before_first_rate:
        for _day, code, rate in rows:
            in_euro.setdefault(code, rate)

    history = {}
    position = 0
    for day in dates:
        while position < len(rows) and rows[position][0] <= day:
            _day, code, rate = rows[position]
            in_euro[code] = rate
            position += 1
        base = in_euro.get(base_code)
        history[day] = {
            pk: in_euro[code] / base
            for pk, code in codes.items()
            if base and code in in_euro
        }
        history[day][base_currency.pk] = Decimal("1")

    return history


@dataclass(frozen=True)
class ComparedCurrency:
    """One of the user's currencies, or one that only BNB's rates are for."""

    # The primary key of the user's currency; otherwise the ISO code.
    key: str
    code: str
    name: str

    def __str__(self):
        return str(self.name)

    @property
    def representation(self):
        return self.code or self.name


def get_own_currencies(user):
    return [
        ComparedCurrency(str(currency.pk), currency.code, currency.name)
        for currency in Currency.objects.filter(author=user)
    ]


def get_currency_choices(user):
    """The currencies of the user's active accounts, and all the others: the
    rest of the user's own and those BNB publishes."""
    own = get_own_currencies(user)
    accounts = user.accounts.filter(is_active=True)
    used = {str(pk) for pk in accounts.values_list("currency", flat=True)}
    unused = [currency for currency in own if currency.key not in used]
    return (
        [currency for currency in own if currency.key in used],
        sorted(
            unused + get_other_currencies(own),
            key=lambda currency: currency.name.casefold(),
        ),
    )


def get_other_currencies(own):
    """The currencies BNB publishes that aren't among the user's own."""
    codes = set(
        ExchangeRate.objects.order_by().values_list("code", flat=True).distinct()
    )
    if codes:
        # What the rates are in.
        codes.add("EUR")
    codes -= {currency.code.upper() for currency in own}
    return sorted(
        (
            ComparedCurrency(code, code, str(CURRENCY_NAMES.get(code, code)))
            for code in codes
        ),
        key=lambda currency: currency.name,
    )


@dataclass(frozen=True)
class Quote:
    """What one unit of a currency is worth in another."""

    rate: Decimal
    # The day the rate is from; between two currencies that aren't the euro, the
    # day of the older of their rates.
    date: date


def _get_quote(latest, currency, base_currency):
    """The Quote from the latest rates, {code: (rate, date)}, or None."""
    code, base_code = currency.code.upper(), base_currency.code.upper()
    dates = [latest[key][1] for key in (code, base_code) if key in latest]
    if code == base_code or len(dates) < 2 - (EURO in (code, base_code)):
        return None
    rate = latest[code][0] if code != EURO else Decimal("1")
    if base_code != EURO:
        rate /= latest[base_code][0]
    return Quote(rate, min(dates))


def _rates_until(day, currencies):
    return (
        ExchangeRate.objects.filter(
            date__lte=day, code__in={currency.code.upper() for currency in currencies}
        )
        .order_by("date")
        .values_list("date", "code", "rate")
    )


def get_quotes_on(base_currency, currencies, day):
    """The latest quote on or before the day for each ComparedCurrency, or None:
    {key: quote}."""
    latest = {
        code: (rate, rate_date)
        for rate_date, code, rate in _rates_until(day, [base_currency, *currencies])
    }
    return {
        currency.key: _get_quote(latest, currency, base_currency)
        for currency in currencies
    }


def get_quote_series(base_currency, currencies, start, end):
    """The quotes that became known from start to end, oldest first:
    {key: [(day, rate)]}. Days without a new rate are left out."""
    latest = {}
    series = {currency.key: [] for currency in currencies}
    last_dates = {}

    all_rates = _rates_until(end, [base_currency, *currencies])
    for day, rates in groupby(all_rates, key=lambda row: row[0]):
        for _day, code, rate in rates:
            latest[code] = (rate, day)
        for currency in currencies:
            quote = _get_quote(latest, currency, base_currency)
            # One of the two rates can be new while the other is old. That isn't
            # a new rate between them.
            if quote is None or quote.date == last_dates.get(currency.key):
                continue
            last_dates[currency.key] = quote.date
            if day >= start:
                series[currency.key].append((day, quote.rate))

    return series
