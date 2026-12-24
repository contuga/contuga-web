"""Calculates a query from the user's transactions."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.db.models import Count, F, Q
from django.db.models.functions import (
    ExtractIsoWeekDay,
    TruncDay,
    TruncMonth,
    TruncWeek,
    TruncYear,
)
from django.utils.dates import WEEKDAYS
from django.utils.formats import date_format, number_format
from django.utils.translation import gettext as _

from contuga.contrib.currencies.rates import get_rates_to
from contuga.contrib.transactions import constants as transaction_constants
from contuga.contrib.transactions.models import Transaction

from .. import constants
from ..utils.aggregates import NOT_TRANSFER, sum_amount
from ..utils.overview import CURRENCY_FIELDS, get_previous_period
from . import query as q
from .labels import GROUP_LABELS, MEASURE_LABELS, date_range

CENT = Decimal("0.01")
TENTH = Decimal("0.1")
MAX_BARS = 12
MAX_SLICES = 8
MAX_SERIES = 6
DEFAULT_TRANSACTIONS = 10

TRUNCATE = {
    q.DAY: TruncDay,
    q.WEEK: TruncWeek,
    q.MONTH: TruncMonth,
    q.YEAR: TruncYear,
}
STEPS = {
    q.DAY: relativedelta(days=1),
    q.WEEK: relativedelta(weeks=1),
    q.MONTH: relativedelta(months=1),
    q.YEAR: relativedelta(years=1),
}
NAMED = {
    q.CATEGORY: ("category__pk", "category__name"),
    q.TAG: ("tags__pk", "tags__name"),
    q.ACCOUNT: ("account__pk", "account__name"),
}


@dataclass
class Cell:
    income: Decimal = Decimal(0)
    spending: Decimal = Decimal(0)
    count: int = 0

    def add(self, other, rate=1):
        self.income += other.income * rate
        self.spending += other.spending * rate
        self.count += other.count

    def value(self, measure):
        if measure == q.SPENDING:
            return self.spending.quantize(CENT)
        if measure == q.INCOME:
            return self.income.quantize(CENT)
        if measure == q.NET:
            return (self.income - self.spending).quantize(CENT)
        if measure == q.COUNT:
            return Decimal(self.count)
        if measure == q.AVERAGE:
            return (self.spending / self.count).quantize(CENT) if self.count else None
        net = self.income - self.spending
        return (net / self.income * 100).quantize(TENTH) if self.income else None


@dataclass
class Table:
    """The cells of one currency: {(group key, split key): Cell}."""

    currency: str
    current: dict
    previous: dict


def run(user, query):
    """The query's results: one, or one per currency when they can't be added
    up. Amounts in several currencies are converted into the base currency
    with the rates on the period's last day, as in the overview."""
    if query.group_by == q.TRANSACTION:
        return list_transactions(user, query)

    names = {}
    current = collect(user, query, query.start_date, query.end_date, names)
    previous = {}
    if query.compare != q.NONE:
        previous = collect(user, query, *compared_period(query), names)
    tables, notes = combine(user, query, current, previous)
    return [Result(query, table, names, notes).build() for table in tables]


def compared_period(query):
    if query.compare == q.PREVIOUS_YEAR:
        year = relativedelta(years=1)
        return query.start_date - year, query.end_date - year
    whole_months = query.start_date.day == 1
    return get_previous_period(
        query.start_date,
        query.end_date,
        constants.MONTHS if whole_months else constants.DAYS,
    )


def matching(user, query, start_date, end_date):
    transactions = Transaction.objects.filter(
        author=user,
        account__is_active=True,
        date__gte=start_date,
        date__lte=end_date,
    ).filter(NOT_TRANSFER)

    if query.measure == q.INCOME:
        transactions = transactions.filter(type=transaction_constants.INCOME)
    elif query.measure in (q.SPENDING, q.COUNT, q.AVERAGE):
        transactions = transactions.filter(type=transaction_constants.EXPENDITURE)

    if query.categories:
        condition = Q(category__in=[c.pk for c in query.categories if c.pk])
        if any(choice.pk is None for choice in query.categories):
            condition |= Q(category__isnull=True)
        transactions = transactions.filter(condition)
    if query.accounts:
        transactions = transactions.filter(account__in=[a.pk for a in query.accounts])
    if query.min_amount is not None:
        transactions = transactions.filter(amount__gte=query.min_amount)
    if query.max_amount is not None:
        transactions = transactions.filter(amount__lte=query.max_amount)

    # In subqueries: a join would count a transaction once per matching tag.
    if query.tags:
        tagged = Transaction.objects.filter(tags__in=[tag.pk for tag in query.tags])
        transactions = transactions.filter(pk__in=tagged.values("pk"))
    if query.texts:
        condition = Q()
        for text in query.texts:
            # Shops are often only in the tags, which receipts fill in.
            condition |= Q(description__icontains=text) | Q(tags__name__icontains=text)
        found = Transaction.objects.filter(condition, author=user)
        transactions = transactions.filter(pk__in=found.values("pk"))
    return transactions


def key_fields(group_by):
    """Expressions for a group's key and its name."""
    if group_by in TRUNCATE:
        return TRUNCATE[group_by]("date"), None
    if group_by == q.WEEKDAY:
        return ExtractIsoWeekDay("date"), None
    if group_by in NAMED:
        key, name = NAMED[group_by]
        return F(key), F(name)
    return None, None


def collect(user, query, start_date, end_date, names):
    """{currency: {(group key, split key): Cell}}, with one query. Fills in
    `names` for the keys that have one."""
    transactions = matching(user, query, start_date, end_date)
    annotations = {}
    for prefix, group in (("group", query.group_by), ("split", query.split_by)):
        key, name = key_fields(group)
        if key is not None:
            annotations[f"{prefix}_key"] = key
        if name is not None:
            annotations[f"{prefix}_name"] = name
        if group == q.TAG:
            transactions = transactions.filter(tags__isnull=False)

    rows = (
        transactions.annotate(**annotations)
        .values(*CURRENCY_FIELDS, *annotations)
        .annotate(
            income=sum_amount(Q(type=transaction_constants.INCOME)),
            spending=sum_amount(Q(type=transaction_constants.EXPENDITURE)),
            count=Count("pk", filter=Q(type=transaction_constants.EXPENDITURE)),
        )
        .order_by()
    )

    chosen_tags = {tag.pk for tag in query.tags}
    currencies = defaultdict(dict)
    for row in rows:
        keys = []
        for prefix, group in (("group", query.group_by), ("split", query.split_by)):
            key = row.get(f"{prefix}_key")
            if f"{prefix}_name" in row:
                names[key] = row[f"{prefix}_name"]
            keys.append(key)
            if group == q.TAG and chosen_tags and key not in chosen_tags:
                break  # Another tag of a transaction that has a chosen one.
        else:
            currency = tuple(row[field] for field in CURRENCY_FIELDS)
            currencies[currency][tuple(keys)] = Cell(
                row["income"], row["spending"], row["count"]
            )
    return dict(currencies)


def currency_label(currency):
    code, name, _pk = currency
    return code or name or ""


def combine(user, query, current, previous):
    """The tables to show, and notes about what was left out of them."""
    currencies = sorted(current | previous, key=currency_label)
    base = user.settings.base_currency
    if len(currencies) < 2 or base is None:
        notes = []
        if len(currencies) > 1:
            notes.append(_("Choose a base currency in your settings to see one total."))
        return [
            Table(
                currency_label(currency),
                current.get(currency, {}),
                previous.get(currency, {}),
            )
            for currency in currencies
        ], notes

    rates = get_rates_to(user, base, query.end_date)
    table = Table(base.code or base.name, defaultdict(Cell), defaultdict(Cell))
    missing = []
    for currency in currencies:
        rate = rates.get(currency[2])
        if rate is None:
            missing.append(currency_label(currency))
            continue
        for source, target in (
            (current.get(currency, {}), table.current),
            (previous.get(currency, {}), table.previous),
        ):
            for keys, cell in source.items():
                target[keys].add(cell, rate)
    notes = [
        _("Converted into %(currency)s with your exchange rates on %(date)s.")
        % {
            "currency": table.currency,
            "date": date_format(query.end_date, "SHORT_DATE_FORMAT"),
        }
    ]
    if missing:
        notes.append(
            _("Left out, because they have no exchange rate: %(currencies)s.")
            % {"currencies": ", ".join(missing)}
        )
    return [table], notes


class Result:
    """One chart with its table, ready to be drawn."""

    def __init__(self, query, table, names, notes):
        self.query = query
        self.table = table
        self.names = names
        self.notes = list(notes)
        self.is_partial = False

    @property
    def unit(self):
        if self.query.measure == q.COUNT:
            return ""
        return "%" if self.query.measure == q.SAVINGS_RATE else self.table.currency

    def build(self):
        if self.query.split_by != q.NONE:
            labels, series = self.split_series()
        else:
            labels, series = self.plain_series()
        if q.TAG in (self.query.group_by, self.query.split_by):
            self.notes.append(
                _("A transaction with several tags counts towards each of them.")
            )
        return {
            "chart": self.query.chart,
            "unit": self.unit,
            "labels": labels,
            "series": [
                {
                    "label": label,
                    "data": [None if value is None else str(value) for value in data],
                }
                for label, data in series
            ],
            "columns": [
                str(GROUP_LABELS[self.query.group_by]),
                *(label for label, _data in series),
            ],
            "rows": [
                [label, *(self.format(data[index]) for _label, data in series)]
                for index, label in enumerate(labels)
            ],
            "compared": self.query.compare != q.NONE,
            "adds_up": self.adds_up,
            "notes": self.notes,
        }

    @property
    def adds_up(self):
        return (
            self.query.measure in q.ADDITIVE
            and q.TAG not in (self.query.group_by, self.query.split_by)
            and not self.is_partial
        )

    def add_partial_note(self, shown, total):
        self.is_partial = True
        self.notes.append(
            _("Showing %(shown)s of %(total)s.") % {"shown": shown, "total": total}
        )

    def format(self, value):
        if value is None:
            return "–"
        decimals = {q.COUNT: 0, q.SAVINGS_RATE: 1}.get(self.query.measure, 2)
        text = number_format(value, decimal_pos=decimals, force_grouping=True)
        return f"{text}{'%' if self.unit == '%' else ' ' + self.unit}".strip()

    def label(self, key):
        group_by = self.query.group_by
        if group_by == q.NONE:
            return str(MEASURE_LABELS[self.query.measure])
        if group_by == q.WEEKDAY:
            return str(WEEKDAYS[key - 1])
        if group_by == q.MONTH:
            return date_format(key, "M Y")
        if group_by == q.YEAR:
            return str(key.year)
        if group_by in q.TIME_GROUPS:
            return date_format(key, "SHORT_DATE_FORMAT")
        return self.name(key)

    def name(self, key):
        return self.names.get(key) or _("Uncategorised")

    def fixed_keys(self, start_date, end_date):
        """The groups that are shown even when nothing falls into them."""
        group_by = self.query.group_by
        if group_by == q.NONE:
            return [None]
        if group_by == q.WEEKDAY:
            return list(range(1, 8))
        if group_by not in q.TIME_GROUPS:
            return None
        day = {
            q.DAY: start_date,
            q.WEEK: start_date - timedelta(days=start_date.weekday()),
            q.MONTH: start_date.replace(day=1),
            q.YEAR: start_date.replace(month=1, day=1),
        }[group_by]
        keys = []
        while day <= end_date:
            keys.append(day)
            day += STEPS[group_by]
        return keys

    def value(self, cells, key, split=None):
        return cells.get((key, split), Cell()).value(self.query.measure)

    def ranked_keys(self, cells):
        def rank(key):
            value = self.value(cells, key)
            return (value is None, -(value or 0), self.name(key))

        return sorted({key for key, _split in cells}, key=rank)

    def plain_series(self):
        query, current, previous = self.query, self.table.current, self.table.previous
        label = str(MEASURE_LABELS[query.measure])
        keys = self.fixed_keys(query.start_date, query.end_date)
        if keys is not None:
            labels = [self.label(key) for key in keys]
            series = [(label, [self.value(current, key) for key in keys])]
            if query.compare != q.NONE:
                before = self.fixed_keys(*compared_period(query))
                data = [self.value(previous, key) for key in before][: len(keys)]
                data += [None] * (len(keys) - len(data))
                series.append((self.compared_label(), data))
            return labels, series

        for key, _split in previous:
            current.setdefault((key, None), Cell())
        keys = self.ranked_keys(current)
        shown = MAX_SLICES if query.chart == q.PIE else query.limit or MAX_BARS
        if query.chart == q.PIE and query.limit:
            shown = min(shown, query.limit)
        if query.chart == q.TABLE and not query.limit:
            shown = q.MAX_LIMIT
        rest = keys[shown:]
        keys = keys[:shown]
        labels = [self.label(key) for key in keys]
        series = [(label, [self.value(current, key) for key in keys])]
        if query.compare != q.NONE:
            series.append(
                (self.compared_label(), [self.value(previous, key) for key in keys])
            )
        # A pie always shows the whole; "top 5" bars show what was asked for.
        adds_up = query.measure in q.ADDITIVE and query.group_by != q.TAG
        if rest and adds_up and (query.chart == q.PIE or not query.limit):
            labels.append(_("Other"))
            for (_label, data), cells in zip(series, (current, previous)):
                data.append(sum(self.value(cells, key) for key in rest))
        elif rest:
            self.add_partial_note(len(keys), len(keys) + len(rest))
        return labels, series

    def split_series(self):
        query, cells = self.query, self.table.current
        groups, splits = defaultdict(Cell), defaultdict(Cell)
        for (key, split), cell in cells.items():
            groups[(key, None)].add(cell)
            splits[(split, None)].add(cell)

        keys = self.fixed_keys(query.start_date, query.end_date)
        if keys is None:
            ranked = self.ranked_keys(groups)
            keys = ranked[: query.limit or MAX_BARS]
            if len(keys) < len(ranked):
                self.add_partial_note(len(keys), len(ranked))
        split_keys = self.ranked_keys(splits)
        rest = split_keys[MAX_SERIES:]
        series = [
            (self.name(split), [self.value(cells, key, split) for key in keys])
            for split in split_keys[:MAX_SERIES]
        ]
        if rest and query.measure in q.ADDITIVE and query.split_by != q.TAG:
            series.append(
                (
                    _("Other"),
                    [
                        sum(self.value(cells, key, split) for split in rest)
                        for key in keys
                    ],
                )
            )
        elif rest:
            self.add_partial_note(MAX_SERIES, len(split_keys))
        return [self.label(key) for key in keys], series

    def compared_label(self):
        return date_range(*compared_period(self.query))


def list_transactions(user, query):
    """The largest matching transactions, in their own currencies."""
    limit = query.limit or DEFAULT_TRANSACTIONS
    transactions = matching(user, query, query.start_date, query.end_date)
    currencies = transactions.order_by(*CURRENCY_FIELDS).values_list(*CURRENCY_FIELDS)
    results = []
    for currency in currencies.distinct():
        rows = (
            transactions.filter(account__currency=currency[2])
            .select_related("category", "account")
            .order_by("-amount", "-date", "pk")[:limit]
        )
        label = currency_label(currency)
        results.append(
            {
                "chart": q.TABLE,
                "unit": label,
                "labels": [],
                "series": [],
                "columns": [
                    _("Date"),
                    _("Description"),
                    _("Category"),
                    _("Account"),
                    _("Amount"),
                ],
                "rows": [
                    [
                        date_format(row.date, "SHORT_DATE_FORMAT"),
                        row.description,
                        row.category.name if row.category else _("Uncategorised"),
                        row.account.name,
                        f"{number_format(row.amount, 2, force_grouping=True)} {label}",
                    ]
                    for row in rows
                ],
                "notes": [],
            }
        )
    return results
