"""Exchange rates published daily by the Bulgarian National Bank (BNB)."""

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.db.models import Q
from django.utils import timezone

from contuga.contrib.settings.models import Settings

from .models import Currency, ExchangeRate

URL = (
    "https://www.bnb.bg/Statistics/StExternalSector/StExchangeRates/"
    "StERForeignCurrencies/index.htm"
)
TIMEOUT = 30
# Fixed since 1999 and not in BNB's file, which lists the other currencies.
EUR_IN_BGN = Decimal("1.95583")
RATE_PLACES = Decimal("0.0000000001")
# "No data for the selected criteria", shown for days without rates.
NO_DATA = "Няма данни по избраните критерии"


class BNBError(Exception):
    pass


@dataclass
class PublishedRates:
    date: date
    # The currency the rates are quoted in: BGN until 2025, EUR from 2026.
    quote: str
    # ISO code -> the value of one unit in the quote currency.
    values: dict


@dataclass
class StoredRates:
    created: list = field(default_factory=list)
    # (currency, rate) pairs whose rate rounds to zero at ten decimals.
    too_small: list = field(default_factory=list)


def download(day):
    params = {
        "downloadOper": "true",
        "group1": "first",
        "firstDays": f"{day.day:02}",
        "firstMonths": f"{day.month:02}",
        "firstYear": day.year,
        "search": "true",
        "showChart": "false",
        "showChartButton": "false",
        "type": "CSV",
    }
    request = Request(f"{URL}?{urlencode(params)}", headers={"User-Agent": "contuga"})

    try:
        # Always the https BNB URL above; only the date parameters change.
        with urlopen(request, timeout=TIMEOUT) as response:  # nosec B310
            content_type = response.headers.get("Content-Type", "")
            body = response.read()
    except OSError as error:
        raise BNBError(f"Couldn't reach BNB: {error}") from error

    text = body.decode("utf-8-sig")

    if "csv" not in content_type:
        # Days without rates, such as weekends, get the HTML page instead.
        if NO_DATA in text:
            return ""
        raise BNBError(f"BNB didn't return a CSV file, but {content_type!r}.")

    return text


def parse(text):
    """The rates in BNB's CSV, or None when nothing was published, as on
    weekends and holidays.

    Until 2025 the columns are: date, name, code, units, BGN, inverse.
    From 2026 they are: date, name, code, foreign per euro, euro per unit.
    """
    rows = [row for row in csv.reader(io.StringIO(text)) if row]
    header_index = next(
        (index for index, row in enumerate(rows) if row[0].strip() == "Date"), None
    )
    if header_index is None:
        return None

    quote = "BGN" if "BGN" in rows[header_index][4] else "EUR"
    published = None
    values = {}

    for row in rows[header_index + 1 :]:
        if len(row) < 5:
            continue
        try:
            published = datetime.strptime(row[0].strip(), "%d.%m.%Y").date()
            if quote == "BGN":
                value = Decimal(row[4]) / Decimal(row[3])
            else:
                # More precise than the rounded "euro per unit" column.
                value = 1 / Decimal(row[3])
        except (ValueError, InvalidOperation, ZeroDivisionError):
            # Unpublished rates are "n/a".
            continue
        values[row[2].strip().upper()] = value

    if not values:
        return None

    values[quote] = Decimal("1")
    if quote == "BGN":
        values.setdefault("EUR", EUR_IN_BGN)
    else:
        values.setdefault("BGN", 1 / EUR_IN_BGN)

    return PublishedRates(date=published, quote=quote, values=values)


def fetch(day=None):
    return parse(download(day or timezone.localdate()))


def store(published, user=None):
    """Save a rate into the base currency for each currency BNB covers, for
    the given user or for everyone with a base currency. Rates the user
    already has for a pair on that date, either way round, are kept."""
    settings = Settings.objects.filter(base_currency__isnull=False).select_related(
        "base_currency"
    )
    if user is not None:
        settings = settings.filter(user=user)

    result = StoredRates()
    for user_settings in settings:
        store_for_user(published, user_settings, result)

    return result


def store_for_user(published, user_settings, result):
    user, base = user_settings.user_id, user_settings.base_currency
    base_value = published.values.get(base.code.upper())
    if base_value is None:
        return

    existing = set(
        ExchangeRate.objects.filter(author=user, date=published.date)
        .filter(Q(from_currency=base) | Q(to_currency=base))
        .values_list("from_currency", "to_currency")
    )

    for currency in Currency.objects.filter(author=user).exclude(pk=base.pk):
        value = published.values.get(currency.code.upper())
        if value is None:
            continue
        if {(currency.pk, base.pk), (base.pk, currency.pk)} & existing:
            continue

        rate = (value / base_value).quantize(RATE_PLACES, ROUND_HALF_UP)
        if not rate:
            result.too_small.append((currency, value / base_value))
            continue

        result.created.append(
            ExchangeRate.objects.create(
                author_id=user,
                from_currency=currency,
                to_currency=base,
                rate=rate,
                date=published.date,
            )
        )
