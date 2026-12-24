"""A written answer from the calculated results. Sent are the question and
totals with the names of categories, tags and accounts: never single
transactions or their descriptions."""

import json
import re
from decimal import Decimal

from django.conf import settings
from django.core import signing
from django.utils.translation import gettext as _

from contuga.contrib.ai import exceptions
from contuga.contrib.ai.answers import parse_json_payload
from contuga.contrib.ai.providers import get_provider
from contuga.contrib.ai.rate_limit import hit_rate_limit

from . import prompts
from . import query as q
from .run import compared_period

MAX_LENGTH = 1500
MAX_AGE = 600
SCHEMA_NAME = "text"
SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
    "additionalProperties": False,
}
TENTH = Decimal("0.1")

_DATE_RE = re.compile(r"\b(\d{1,4})([./-])(\d{1,2})\2(\d{1,4})\b")
_SPACES = " \u00a0\u202f'’"
_NUMBER_RE = re.compile(
    rf"\d{{1,3}}(?:[{_SPACES}.,]\d{{3}})+(?:[.,]\d+)?(?!\d)|\d+(?:[.,]\d+)?"
)


def percent(part, whole):
    return str((part / whole * 100).quantize(TENTH)) if whole else None


def describe_result(query, result):
    """A result with the shares, totals and changes worked out, so that the
    model has nothing left to calculate."""
    series = [
        (item["label"], [None if v is None else Decimal(v) for v in item["data"]])
        for item in result["series"]
    ]
    first = series[0][1]
    known = [value for value in first if value is not None]
    totals = {}
    if result["adds_up"]:
        totals = {
            label: sum((v for v in data if v is not None), Decimal(0))
            for label, data in series
        }
    has_shares = (
        totals
        and len(series) == 1
        and query.group_by != q.NONE
        and query.measure in (q.SPENDING, q.INCOME, q.COUNT)
    )

    rows = []
    for index, label in enumerate(result["labels"]):
        values = [data[index] for _label, data in series]
        row = {
            "label": label,
            "values": {
                name: None if value is None else str(value)
                for (name, _data), value in zip(series, values)
            },
        }
        if has_shares:
            row["share_percent"] = percent(values[0], totals[series[0][0]])
        if result["compared"] and None not in values:
            row["change_percent"] = change(*values)
        rows.append(row)

    described = {
        "unit": result["unit"],
        "grouped_by": result["columns"][0],
        "rows": rows,
        "notes": result["notes"],
    }
    if len(rows) > 1:
        described["totals"] = {name: str(total) for name, total in totals.items()}
        if result["compared"] and totals:
            described["total_change_percent"] = change(*totals.values())
        if query.is_over_time and query.split_by == q.NONE and result["adds_up"]:
            average = sum(known) / len(known)
            described["average_per_row"] = str(average.quantize(Decimal("0.01")))
    return described


def change(current, previous):
    # A percentage of a negative net says nothing.
    return percent(current - previous, previous) if previous > 0 else None


def figures(query, understood, results):
    described = {
        "analysis": understood,
        "period": [query.start_date.isoformat(), query.end_date.isoformat()],
        "results": [describe_result(query, result) for result in results],
    }
    if query.compare != q.NONE:
        described["compared_period"] = [
            day.isoformat() for day in compared_period(query)
        ]
    return described


def salt(user):
    return f"analytics.ask.text.{user.pk}"


def seal(user, question, analyses):
    """The figures for the browser to ask for a text with. Signed, so that only
    what was calculated here can be described."""
    return signing.dumps(
        {"question": question, "analyses": analyses}, salt=salt(user), compress=True
    )


def write(user, sealed):
    """Raises signing.BadSignature for figures that aren't the user's or are
    too old, and an AIError when the provider fails or makes up a number."""
    data = signing.loads(sealed, salt=salt(user), max_age=MAX_AGE)
    if not hit_rate_limit("ask-text-rate", user, settings.ASK_RATE_LIMIT):
        raise exceptions.RateLimited(_("Too many requests. Try again later."))

    answer = get_provider(user).answer(
        prompts.TEXT_SYSTEM_PROMPT, prompts.build_text_prompt(data), SCHEMA, SCHEMA_NAME
    )
    text = " ".join(parse_json_payload(answer, SCHEMA)["text"].split())
    if not text:
        raise exceptions.ExtractionFailed(_("The model returned no answer."))
    if invented_numbers(text, data):
        raise exceptions.ExtractionFailed(
            _("The written answer didn't match the figures, so it was left out.")
        )
    return text[:MAX_LENGTH]


def numbers(text):
    """The numbers in a text, each as its possible (value, decimals)."""
    found = []

    def take_date(match):
        found.extend([(Decimal(match[i]), 0)] for i in (1, 3, 4))
        return " "

    text = _DATE_RE.sub(take_date, text)
    for token in _NUMBER_RE.findall(text):
        token = re.sub(f"[{_SPACES}]", "", token)
        whole, separator, decimals = re.match(r"(.*?)(?:([.,])(\d+))?$", token).groups()
        whole = re.sub("[.,]", "", whole)
        readings = []
        if separator:
            readings.append((Decimal(f"{whole}.{decimals}"), len(decimals)))
        # "1,234" is a thousand or a fraction, depending on the language.
        if not separator or len(decimals) == 3:
            readings.append((Decimal(whole + (decimals or "")), 0))
        found.append(readings)
    return found


def rounding(value, decimals):
    """The step a number looks rounded to: 0.1 for 12.3, 100 for 1,200."""
    step = Decimal(1).scaleb(-decimals)
    while (
        not decimals and value and value % (step * 10) == 0 and step * 10 <= value / 10
    ):
        step *= 10
    return step


def invented_numbers(text, data):
    known = {
        value
        for readings in numbers(json.dumps(data, ensure_ascii=False))
        for value, _decimals in readings
    }
    # Such as "in three of the 12 months".
    rows = max(
        len(result["rows"])
        for analysis in data["analyses"]
        for result in analysis["results"]
    )

    def is_known(value, decimals):
        if not decimals and value <= rows:
            return True
        margin = rounding(value, decimals) / 2
        return any(abs(value - other) <= margin for other in known)

    return [
        readings[0][0]
        for readings in numbers(text)
        if not any(is_known(*reading) for reading in readings)
    ]
