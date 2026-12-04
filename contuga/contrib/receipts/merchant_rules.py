"""Categories learned from saved scanned receipts, keyed by merchant."""

from contuga.contrib.categories import constants as category_constants

from .models import MerchantCategoryRule

MAX_MERCHANT_LENGTH = MerchantCategoryRule._meta.get_field("merchant").max_length

EXPENDITURE_CATEGORY_TYPES = (category_constants.ALL, category_constants.EXPENDITURE)


def normalize_merchant(name):
    """So that "LIDL  Sofia " and "lidl sofia" share a rule."""
    return " ".join((name or "").split()).casefold()[:MAX_MERCHANT_LENGTH]


def learned_category(user, merchant):
    """The user's learned expenditure category for `merchant`, or None."""
    key = normalize_merchant(merchant)
    if not key:
        return None
    rule = (
        MerchantCategoryRule.objects.filter(
            user=user,
            merchant=key,
            category__author=user,
            category__transaction_type__in=EXPENDITURE_CATEGORY_TYPES,
        )
        .select_related("category")
        .first()
    )
    return rule.category if rule else None


def remember_category(user, merchant, category):
    key = normalize_merchant(merchant)
    if not key or category is None or category.author_id != user.pk:
        return
    MerchantCategoryRule.objects.update_or_create(
        user=user, merchant=key, defaults={"category": category}
    )
