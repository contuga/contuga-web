"""Categories learned from saved scanned receipts, keyed by merchant.

They're kept as learned category rules, so they're listed and editable
with the user's own rules, which take precedence over them."""

from contuga.contrib.categories import constants as category_constants
from contuga.contrib.categories import rules
from contuga.contrib.categories.models import CategoryRule, normalize_text

MAX_MERCHANT_LENGTH = CategoryRule._meta.get_field("pattern").max_length

EXPENDITURE_CATEGORY_TYPES = (category_constants.ALL, category_constants.EXPENDITURE)


def normalize_merchant(name):
    """So that "LIDL  Sofia " and "lidl sofia" share a rule."""
    return normalize_text(name)[:MAX_MERCHANT_LENGTH]


def learned_category(user, merchant):
    """The expenditure category for `merchant`, or None: from the user's own
    rules first, then from what earlier receipts taught."""
    key = normalize_merchant(merchant)
    if not key:
        return None
    rule = rules.match(user, key, category_constants.EXPENDITURE)
    return rule.category if rule else None


def remember_category(user, merchant, category):
    key = normalize_merchant(merchant)
    if (
        not key
        or category is None
        or category.author_id != user.pk
        or category.transaction_type not in EXPENDITURE_CATEGORY_TYPES
    ):
        return
    CategoryRule.objects.update_or_create(
        author=user,
        pattern=key,
        source=CategoryRule.LEARNED,
        defaults={
            "category": category,
            "match_type": CategoryRule.EQUALS,
            "transaction_type": category_constants.EXPENDITURE,
        },
    )
