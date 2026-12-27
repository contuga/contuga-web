"""Exchange rates published daily by the Bulgarian National Bank (BNB)."""

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.utils import timezone

from .models import ExchangeRate

URL = (
    "https://www.bnb.bg/Statistics/StExternalSector/StExchangeRates/"
    "StERForeignCurrencies/index.htm"
)
TIMEOUT = 30
# Fixed since 1999 and not in BNB's file, which lists the other currencies.
EUR_IN_BGN = Decimal("1.95583")
RATE_PLACES = Decimal("0.00000000000001")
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


def store(published):
    """Save the rates that aren't yet, in euro, and return how many were new."""
    day = ExchangeRate.objects.filter(date=published.date)
    before = day.count()
    euro = published.values["EUR"]
    rates = [
        ExchangeRate(
            code=code,
            date=published.date,
            rate=(value / euro).quantize(RATE_PLACES, ROUND_HALF_UP),
        )
        for code, value in published.values.items()
        if code != "EUR"
    ]
    ExchangeRate.objects.bulk_create(
        # One that rounds to zero couldn't be converted back.
        [rate for rate in rates if rate.rate],
        ignore_conflicts=True,
    )
    return day.count() - before
