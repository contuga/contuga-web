"""Turn a ParsedReceipt into values for the transaction form."""

import datetime
import uuid
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings as django_settings
from django.db.models import Count
from django.utils import timezone
from django.utils.translation import get_language
from django.utils.translation import gettext as _

from contuga.contrib.accounts.models import Account
from contuga.contrib.categories import constants as category_constants
from contuga.contrib.categories.models import Category
from contuga.contrib.settings.models import Settings
from contuga.contrib.tags.models import Tag
from contuga.contrib.transactions import constants as transaction_constants
from contuga.contrib.transactions.models import Transaction

from . import merchant_rules
from .extractors.base import ReceiptContext
from .extractors.prompt import MAX_TAGS

MAX_AMOUNT = Decimal("1000000")
MAX_FUTURE_DAYS = 1
MAX_AGE_YEARS = 2
MAX_TAG_CHOICES = 50
LOW_CONFIDENCE = 0.7

EXPENDITURE_CATEGORY_TYPES = (category_constants.ALL, category_constants.EXPENDITURE)


def expenditure_categories(user):
    """The user's categories that can be used for expenditures."""
    return Category.objects.filter(
        author=user, transaction_type__in=EXPENDITURE_CATEGORY_TYPES
    )


def get_category_choices(user):
    """(id, name, description) tuples passed to the extractor."""
    return [
        (str(pk), name, description)
        for pk, name, description in expenditure_categories(user)
        .order_by("name")
        .values_list("pk", "name", "description")
    ]


def get_tag_choices(user, limit=MAX_TAG_CHOICES):
    """Names of the user's most-used tags, most used first."""
    return list(
        Tag.objects.filter(author=user)
        .annotate(usage=Count("transactions"))
        .order_by("-usage", "name")
        .values_list("name", flat=True)[:limit]
    )


def get_currency_code(user, user_settings=None):
    """The currency of the default account, else of the most-used active one."""
    default = user_settings.default_account if user_settings else None
    if default is not None and default.is_active and default.owner_id == user.pk:
        if default.currency:
            return default.currency.code
    account = (
        Account.objects.filter(owner=user, is_active=True, currency__isnull=False)
        .annotate(usage=Count("transactions"))
        .order_by("-usage", "name", "created_at")
        .select_related("currency")
        .first()
    )
    return account.currency.code if account else ""


def build_receipt_context(user):
    """The ReceiptContext for a request made now by `user`.

    Uses the interface language that is active now, so call it while serving
    the request. Lists that a setting switches off are left empty.
    """
    user_settings = (
        Settings.objects.filter(user=user)
        .select_related("default_account__currency")
        .first()
    )
    fill_category = user_settings.receipt_fill_category if user_settings else True
    fill_tags = user_settings.receipt_fill_tags if user_settings else True
    return ReceiptContext(
        categories=tuple(get_category_choices(user)) if fill_category else (),
        tags=tuple(get_tag_choices(user)) if fill_tags else (),
        language=get_language() or django_settings.LANGUAGE_CODE,
        currency_code=get_currency_code(user, user_settings),
        today=timezone.localdate(),
        instructions=user_settings.receipt_instructions if user_settings else "",
        fill_category=fill_category,
        fill_tags=fill_tags,
    )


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


def _reading(parsed, warnings):
    """Warn about what the model couldn't read, or wasn't sure it read right."""
    messages = {
        "total": _("The total couldn't be read from the receipt."),
        "date": _("The date couldn't be read from the receipt."),
        "currency_code": _("The currency couldn't be read from the receipt."),
    }
    warnings.extend(
        message for name, message in messages.items() if name in parsed.unreadable
    )
    if parsed.confidence is not None and parsed.confidence < LOW_CONFIDENCE:
        warnings.append(
            _("The receipt was hard to read. Please check the total and the date.")
        )


def _parse_uuid(value):
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        return None


def _merchant_key(parsed):
    return (parsed.merchant_tag or parsed.merchant or "").strip()


def _category(user, user_settings, parsed, fields, warnings):
    learned = merchant_rules.learned_category(user, _merchant_key(parsed))
    if learned is not None:
        fields["category"] = str(learned.pk)
        return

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


def _tags(user, parsed, fields):
    """Fill `fields["tags"]` with the shop tag and the suggested known tags."""
    existing = {}
    for name in (
        Tag.objects.filter(author=user).order_by("name").values_list("name", flat=True)
    ):
        existing.setdefault(name.casefold(), name)

    names = {}
    if parsed.merchant_tag:
        # An existing tag with another spelling is reused, so "LIDL" doesn't
        # create a second tag next to "Lidl". Otherwise it's a new tag.
        name = existing.get(parsed.merchant_tag.casefold(), parsed.merchant_tag)
        names.setdefault(name.casefold(), name)

    suggested = {}
    for tag in parsed.tags:
        name = existing.get(tag.casefold())
        if name is not None:
            suggested.setdefault(name.casefold(), name)
    for key, name in list(suggested.items())[:MAX_TAGS]:
        names.setdefault(key, name)

    if names:
        fields["tags"] = list(names.values())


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
    and explained in `warnings`, so the form keeps its own defaults. With
    `receipt_fill_category` or `receipt_fill_tags` off, the matching field is
    left out altogether. A category learned for the merchant wins over the
    provider's suggestion.
    """
    user_settings = (
        Settings.objects.filter(user=user)
        .select_related("default_account__currency", "default_expenditures_category")
        .first()
    )
    fields = {"type": transaction_constants.EXPENDITURE}
    warnings = []

    _reading(parsed, warnings)
    _amount(parsed, fields, warnings)
    _date(parsed, fields, warnings)
    _account(user, user_settings, parsed, fields, warnings)
    if user_settings is None or user_settings.receipt_fill_category:
        _category(user, user_settings, parsed, fields, warnings)
        merchant = _merchant_key(parsed)
        if merchant:
            # Sent back with the saved form, so the chosen category is learned.
            fields["receipt_merchant"] = merchant[: merchant_rules.MAX_MERCHANT_LENGTH]
    _description(parsed, fields)
    if user_settings is None or user_settings.receipt_fill_tags:
        _tags(user, parsed, fields)

    return {"fields": fields, "warnings": warnings}
