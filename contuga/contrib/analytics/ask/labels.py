"""How a query and its parts are named to the user."""

from django.utils.formats import date_format, number_format
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, pgettext_lazy

from . import query as q

MEASURE_LABELS = {
    q.SPENDING: gettext_lazy("Expenditures"),
    q.INCOME: gettext_lazy("Income"),
    q.NET: gettext_lazy("Net"),
    q.COUNT: gettext_lazy("Number of expenditures"),
    q.AVERAGE: gettext_lazy("Average expenditure"),
    q.SAVINGS_RATE: gettext_lazy("Savings rate"),
}
GROUP_LABELS = {
    q.NONE: gettext_lazy("Total"),
    q.DAY: gettext_lazy("Day"),
    q.WEEK: gettext_lazy("Week from"),
    q.MONTH: gettext_lazy("Month"),
    q.YEAR: gettext_lazy("Year"),
    q.WEEKDAY: gettext_lazy("Day of the week"),
    q.CATEGORY: gettext_lazy("Category"),
    q.TAG: gettext_lazy("Tag"),
    q.ACCOUNT: gettext_lazy("Account"),
}
# Translators: these follow "by", as in "Expenditures by month"
BY_LABELS = {
    q.DAY: pgettext_lazy("grouped by", "day"),
    q.WEEK: pgettext_lazy("grouped by", "week"),
    q.MONTH: pgettext_lazy("grouped by", "month"),
    q.YEAR: pgettext_lazy("grouped by", "year"),
    q.WEEKDAY: pgettext_lazy("grouped by", "day of the week"),
    q.CATEGORY: pgettext_lazy("grouped by", "category"),
    q.TAG: pgettext_lazy("grouped by", "tag"),
    q.ACCOUNT: pgettext_lazy("grouped by", "account"),
}


def date_range(start_date, end_date):
    start, end = (
        date_format(day, "SHORT_DATE_FORMAT") for day in (start_date, end_date)
    )
    return start if start == end else f"{start} – {end}"


def describe(query, compared=None):
    """What was calculated, so a misunderstood question is easy to spot."""
    return " · ".join(
        [
            subject(query),
            *conditions(query),
            date_range(query.start_date, query.end_date),
        ]
        + (
            [_("compared with %(period)s") % {"period": date_range(*compared)}]
            if compared
            else []
        )
    )


def subject(query):
    if query.group_by == q.TRANSACTION:
        return (
            _("Largest incomes")
            if query.measure == q.INCOME
            else _("Largest expenditures")
        )
    names = {"measure": MEASURE_LABELS[query.measure]}
    if query.group_by == q.NONE:
        return str(names["measure"])
    names["group"] = BY_LABELS[query.group_by]
    if query.split_by == q.NONE:
        return _("%(measure)s by %(group)s") % names
    names["split"] = BY_LABELS[query.split_by]
    return _("%(measure)s by %(group)s and %(split)s") % names


def conditions(query):
    parts = [
        ", ".join(choice.name for choice in choices)
        for choices in (query.categories, query.tags, query.accounts)
        if choices
    ]
    if query.texts:
        parts.append(
            _("description or tag contains %(texts)s")
            % {"texts": ", ".join(f"“{text}”" for text in query.texts)}
        )
    if query.min_amount is not None:
        parts.append(
            _("at least %(amount)s") % {"amount": number_format(query.min_amount)}
        )
    if query.max_amount is not None:
        parts.append(
            _("at most %(amount)s") % {"amount": number_format(query.max_amount)}
        )
    return parts
