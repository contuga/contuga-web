"""Turn a ParsedReceipt into values for the transaction form."""

import datetime
import uuid
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone
from django.utils.translation import gettext as _

from contuga.contrib.accounts.models import Account
from contuga.contrib.categories import constants as category_constants
from contuga.contrib.categories.models import Category
from contuga.contrib.settings.models import Settings
from contuga.contrib.transactions import constants as transaction_constants
from contuga.contrib.transactions.models import Transaction

MAX_AMOUNT = Decimal("1000000")
MAX_FUTURE_DAYS = 1
MAX_AGE_YEARS = 2

EXPENDITURE_CATEGORY_TYPES = (category_constants.ALL, category_constants.EXPENDITURE)


def expenditure_categories(user):
    """The user's categories that can be used for expenditures."""
    return Category.objects.filter(
        author=user, transaction_type__in=EXPENDITURE_CATEGORY_TYPES
    )


def get_category_choices(user):
    """(id, name) pairs passed to the extractor."""
    return [
        (str(pk), name)
        for pk, name in expenditure_categories(user)
        .order_by("name")
        .values_list("pk", "name")
    ]


def _years_before(date, years):
    try:
        return date.replace(year=date.year - years)
    except ValueError:  # 29 February
        return date.replace(year=date.year - years, day=28)


def _amount(parsed, fields, warnings):
    if parsed.total is None:
        return
    amount = parsed.total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if Decimal("0") < amount < MAX_AMOUNT:
        fields["amount"] = str(amount)
    else:
        warnings.append(
            _("The total read from the receipt (%(total)s) was ignored.")
            % {"total": parsed.total}
        )


def _date(parsed, fields, warnings):
    if parsed.date is None:
        return
    today = timezone.localdate()
    latest = today + datetime.timedelta(days=MAX_FUTURE_DAYS)
    earliest = _years_before(today, MAX_AGE_YEARS)
    if parsed.date > latest:
        warnings.append(
            _(
                "The date read from the receipt (%(date)s) is in the future and was ignored."
            )
            % {"date": parsed.date.isoformat()}
        )
    elif parsed.date < earliest:
        warnings.append(
            _("The date read from the receipt (%(date)s) is too old and was ignored.")
            % {"date": parsed.date.isoformat()}
        )
    else:
        fields["date"] = parsed.date.isoformat()


def _parse_uuid(value):
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        return None


def _category(user, user_settings, parsed, fields, warnings):
    allowed = expenditure_categories(user)

    if parsed.category_id:
        pk = _parse_uuid(parsed.category_id)
        category = allowed.filter(pk=pk).first() if pk else None
        if category is not None:
            fields["category"] = str(category.pk)
            return
        warnings.append(
            _("The suggested category isn't one of your categories and was ignored.")
        )

    default = user_settings.default_expenditures_category if user_settings else None
    if default is not None and allowed.filter(pk=default.pk).exists():
        fields["category"] = str(default.pk)


def _currency_matches(account, currency_code):
    code = account.currency.code if account.currency else ""
    return bool(code) and code.upper() == currency_code.upper()


def _account(user, user_settings, parsed, fields, warnings):
    active = Account.objects.filter(owner=user, is_active=True)
    default = user_settings.default_account if user_settings else None
    if default is not None and not (default.is_active and default.owner_id == user.pk):
        default = None

    currency_code = parsed.currency_code
    if not currency_code:
        if default is not None:
            fields["account"] = str(default.pk)
        return

    if default is not None and _currency_matches(default, currency_code):
        fields["account"] = str(default.pk)
        return

    account = (
        active.filter(currency__code__iexact=currency_code)
        .order_by("name", "created_at")
        .first()
    )
    if account is not None:
        fields["account"] = str(account.pk)
        return

    if default is not None:
        fields["account"] = str(default.pk)
        warnings.append(
            _(
                "The receipt is in %(currency)s, which doesn't match the currency "
                "of the selected account."
            )
            % {"currency": currency_code}
        )
    else:
        warnings.append(
            _("You have no active account in %(currency)s.")
            % {"currency": currency_code}
        )


def _description(parsed, fields):
    merchant = (parsed.merchant or "").strip()
    description = (parsed.description or "").strip()
    if merchant and description.lower().startswith(merchant.lower()):
        text = description
    else:
        text = " - ".join(part for part in (merchant, description) if part)
    if text:
        max_length = Transaction._meta.get_field("description").max_length
        fields["description"] = text[:max_length]


def build_form_suggestion(user, parsed):
    """Return ``{"fields": {...}, "warnings": [...]}`` for the transaction form.

    Field names match TransactionForm. Values that fail a check are left out
    and explained in `warnings`, so the form keeps its own defaults.
    """
    user_settings = (
        Settings.objects.filter(user=user)
        .select_related("default_account__currency", "default_expenditures_category")
        .first()
    )
    fields = {"type": transaction_constants.EXPENDITURE}
    warnings = []

    _amount(parsed, fields, warnings)
    _date(parsed, fields, warnings)
    _account(user, user_settings, parsed, fields, warnings)
    _category(user, user_settings, parsed, fields, warnings)
    _description(parsed, fields)

    return {"fields": fields, "warnings": warnings}
