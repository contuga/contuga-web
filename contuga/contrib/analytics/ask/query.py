"""The analysis a question asks for, as the AI provider describes it.

The model only chooses from what is here. Everything it answers is checked, and
the categories, tags and accounts it names are looked up among the user's own."""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.db.models import Count
from django.utils import timezone
from django.utils.translation import gettext as _

from contuga.contrib.accounts.models import Account
from contuga.contrib.ai.answers import invalid_answer, load_json_object, matches
from contuga.contrib.ai.exceptions import ExtractionFailed
from contuga.contrib.categories.models import Category
from contuga.contrib.tags.models import Tag

from ..constants import MIN_DATE

NONE = "none"

SPENDING = "spending"
INCOME = "income"
NET = "net"
COUNT = "count"
AVERAGE = "average"
SAVINGS_RATE = "savings_rate"
MEASURES = (SPENDING, INCOME, NET, COUNT, AVERAGE, SAVINGS_RATE)
# Parts of these add up to a meaningful whole.
ADDITIVE = (SPENDING, INCOME, NET, COUNT)

DAY = "day"
WEEK = "week"
MONTH = "month"
YEAR = "year"
WEEKDAY = "weekday"
CATEGORY = "category"
TAG = "tag"
ACCOUNT = "account"
TRANSACTION = "transaction"
TIME_GROUPS = (DAY, WEEK, MONTH, YEAR)
GROUPS = (NONE, *TIME_GROUPS, WEEKDAY, CATEGORY, TAG, ACCOUNT, TRANSACTION)
SPLITS = (NONE, CATEGORY, TAG, ACCOUNT)

PREVIOUS_PERIOD = "previous_period"
PREVIOUS_YEAR = "previous_year"
COMPARISONS = (NONE, PREVIOUS_PERIOD, PREVIOUS_YEAR)

FIGURE = "figure"
BAR = "bar"
STACKED_BAR = "stacked_bar"
LINE = "line"
PIE = "pie"
TABLE = "table"
CHARTS = (FIGURE, BAR, STACKED_BAR, LINE, PIE, TABLE)

MAX_QUERIES = 3
MAX_TEXTS = 5
MAX_LIMIT = 50
MAX_TITLE_LENGTH = 120
MAX_REASON_LENGTH = 300
MAX_TAG_CHOICES = 50
MAX_DAYS = 92
MAX_WEEKS = 53
DEFAULT_MONTHS = 12

UNCATEGORISED = "c0"

_STRINGS = {"type": "array", "items": {"type": "string"}}
QUERY_PROPERTIES = {
    "title": {"type": "string"},
    "measure": {"type": "string", "enum": list(MEASURES)},
    "group_by": {"type": "string", "enum": list(GROUPS)},
    "split_by": {"type": "string", "enum": list(SPLITS)},
    "categories": _STRINGS,
    "tags": _STRINGS,
    "accounts": _STRINGS,
    "texts": _STRINGS,
    "min_amount": {"type": "number"},
    "max_amount": {"type": "number"},
    "start_date": {"type": "string"},
    "end_date": {"type": "string"},
    "compare": {"type": "string", "enum": list(COMPARISONS)},
    "chart": {"type": "string", "enum": list(CHARTS)},
    "limit": {"type": "integer"},
}
QUERY_SCHEMA = {
    "type": "object",
    "properties": QUERY_PROPERTIES,
    "required": list(QUERY_PROPERTIES),
    "additionalProperties": False,
}
SCHEMA_NAME = "analysis"
SCHEMA = {
    "type": "object",
    "properties": {
        "cannot_answer": {"type": "string"},
        "queries": {"type": "array", "items": QUERY_SCHEMA},
    },
    "required": ["cannot_answer", "queries"],
    "additionalProperties": False,
}
# For models that can't be held to the schema and leave out what isn't used.
_DEFAULTS = {
    "title": "",
    "group_by": NONE,
    "split_by": NONE,
    "categories": [],
    "tags": [],
    "accounts": [],
    "texts": [],
    "min_amount": 0,
    "max_amount": 0,
    "start_date": "",
    "end_date": "",
    "compare": NONE,
    "chart": BAR,
    "limit": 0,
}


class CannotAnswer(Exception):
    """The question can't be answered from the user's transactions."""


@dataclass(frozen=True)
class Choice:
    pk: object
    name: str


@dataclass(frozen=True)
class Query:
    measure: str
    start_date: date
    end_date: date
    title: str = ""
    group_by: str = NONE
    split_by: str = NONE
    # Choices; one without a pk stands for uncategorised transactions.
    categories: tuple[Choice, ...] = ()
    tags: tuple[Choice, ...] = ()
    accounts: tuple[Choice, ...] = ()
    texts: tuple[str, ...] = ()
    min_amount: Decimal | None = None
    max_amount: Decimal | None = None
    compare: str = NONE
    chart: str = BAR
    limit: int = 0

    @property
    def is_over_time(self):
        return self.group_by in TIME_GROUPS


@dataclass(frozen=True)
class Choices:
    """The names the model can filter by, under short aliases: it can't
    mistype an alias as easily as an id, and never sees one of ours."""

    categories: dict
    tags: dict
    accounts: dict

    @classmethod
    def for_user(cls, user):
        tags = Tag.objects.filter(author=user).annotate(usage=Count("transactions"))
        return cls.of(
            Category.objects.filter(author=user).order_by("name"),
            tags.order_by("-usage", "name")[:MAX_TAG_CHOICES],
            Account.objects.filter(owner=user, is_active=True).order_by("name"),
        )

    @classmethod
    def of(cls, categories, tags, accounts):
        def aliases(prefix, items):
            return {
                f"{prefix}{number}": Choice(item.pk, item.name)
                for number, item in enumerate(items, start=1)
            }

        uncategorised = {UNCATEGORISED: Choice(None, _("Uncategorised"))}
        return cls(
            {**uncategorised, **aliases("c", categories)},
            aliases("t", tags),
            aliases("a", accounts),
        )

    def names(self):
        return {
            kind: {alias: choice.name for alias, choice in getattr(self, kind).items()}
            for kind in ("categories", "tags", "accounts")
        }


def parse(text, choices, today=None):
    """The queries in a model's answer. Raises ExtractionFailed for one that
    can't be used, and CannotAnswer with the model's reason."""
    today = today or timezone.localdate()
    answer = load_json_object(text)
    queries = answer.get("queries") or []
    if not isinstance(queries, list):
        raise invalid_answer()
    if not queries:
        reason = answer.get("cannot_answer")
        reason = " ".join(reason.split()) if isinstance(reason, str) else ""
        raise CannotAnswer(
            reason[:MAX_REASON_LENGTH]
            or _("This can't be answered from your transactions.")
        )
    return [build(data, choices, today) for data in queries[:MAX_QUERIES]]


def build(data, choices, today):
    if not isinstance(data, dict):
        raise invalid_answer()
    data = {
        name: data[name] if data.get(name) is not None else _DEFAULTS.get(name)
        for name in QUERY_PROPERTIES
    }
    if not matches(data, QUERY_SCHEMA):
        raise invalid_answer()

    start_date, end_date = period(data["start_date"], data["end_date"], today)
    texts = (" ".join(text.split()) for text in data["texts"])
    return normalize(
        Query(
            title=" ".join(data["title"].split())[:MAX_TITLE_LENGTH],
            measure=data["measure"],
            group_by=data["group_by"],
            split_by=data["split_by"],
            categories=pick(data["categories"], choices.categories),
            tags=pick(data["tags"], choices.tags),
            accounts=pick(data["accounts"], choices.accounts),
            texts=tuple(dict.fromkeys(text for text in texts if text))[:MAX_TEXTS],
            min_amount=amount(data["min_amount"]),
            max_amount=amount(data["max_amount"]),
            start_date=start_date,
            end_date=end_date,
            compare=data["compare"],
            chart=data["chart"],
            limit=min(max(data["limit"], 0), MAX_LIMIT),
        )
    )


def pick(aliases, choices):
    # An unknown one isn't skipped: that would answer another question.
    if any(alias not in choices for alias in aliases):
        raise invalid_answer()
    return tuple(choices[alias] for alias in dict.fromkeys(aliases))


def amount(value):
    value = Decimal(str(value))
    if not value.is_finite():
        raise invalid_answer()
    return value if value > 0 else None


def period(start, end, today):
    def parse_date(value):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            raise invalid_answer() from None

    end_date = min(parse_date(end), today) if end.strip() else today
    if start.strip():
        start_date = max(parse_date(start), MIN_DATE)
    else:
        start_date = end_date.replace(day=1) - relativedelta(months=DEFAULT_MONTHS - 1)
        start_date = max(start_date, MIN_DATE)
    if start_date > today:
        raise CannotAnswer(_("That period is in the future."))
    if start_date > end_date:
        raise ExtractionFailed(_("The model's answer could not be read."))
    return start_date, end_date


def normalize(query):
    """The closest query that can be drawn. What was asked for and what is
    shown can then differ, so the page describes the result of this."""
    changes = {}
    group_by, split_by, compare = query.group_by, query.split_by, query.compare
    days = (query.end_date - query.start_date).days + 1

    if group_by == NONE and split_by != NONE:
        group_by, split_by = split_by, NONE
    if group_by == DAY and days > MAX_DAYS:
        group_by = WEEK
    if group_by == WEEK and days > MAX_WEEKS * 7:
        group_by = MONTH
    if group_by == TRANSACTION:
        split_by, compare = NONE, NONE
        if query.measure != INCOME:
            changes["measure"] = SPENDING
    if split_by == group_by or compare != NONE:
        split_by = NONE
    if repeats_a_tag(query):
        changes["texts"] = ()

    query = replace(
        query, group_by=group_by, split_by=split_by, compare=compare, **changes
    )
    return replace(query, chart=fitting_chart(query))


def repeats_a_tag(query):
    """Whether the texts are spellings of a chosen tag. Requiring both would
    leave out what is tagged under another spelling."""
    names = [tag.name.casefold() for tag in query.tags]
    return any(
        text.casefold() in name or name in text.casefold()
        for text in query.texts
        for name in names
    )


def fitting_chart(query):
    chart = query.chart
    if query.group_by == TRANSACTION or chart == TABLE:
        return TABLE
    if query.group_by == NONE:
        return FIGURE
    if chart == LINE and query.is_over_time:
        return LINE
    if chart == STACKED_BAR and can_stack(query):
        return STACKED_BAR
    if chart == PIE and can_slice(query):
        return PIE
    return BAR


def can_stack(query):
    # A transaction counts towards each of its tags, so tags don't add up.
    return (
        query.split_by not in (NONE, TAG)
        and query.group_by != TAG
        and query.measure in (SPENDING, INCOME, COUNT)
    )


def can_slice(query):
    return (
        not query.is_over_time
        and query.group_by != TAG
        and query.split_by == NONE
        and query.compare == NONE
        and query.measure in (SPENDING, INCOME, COUNT)
    )
