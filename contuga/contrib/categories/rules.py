from django.db.models import Case, F, IntegerField, Value, When
from django.utils import timezone

from .models import CategoryRule, normalize_text


class RuleSet:
    """A user's enabled rules, loaded once and matched in memory, so matching
    many transactions (an import) doesn't query per transaction. Manual rules
    win over learned ones, then lower priority numbers."""

    def __init__(self, user):
        self.rules = list(
            CategoryRule.objects.filter(author=user, is_enabled=True)
            .select_related("category")
            .prefetch_related("tags")
            .annotate(
                source_order=Case(
                    When(source=CategoryRule.MANUAL, then=Value(0)),
                    default=Value(1),
                    output_field=IntegerField(),
                )
            )
            .order_by("source_order", "priority", "created_at")
        )

    def match(self, description, transaction_type, account=None, amount=None):
        """The first rule for the transaction, or None."""
        normalized = normalize_text(description)
        if not normalized:
            return None
        return next(
            (
                rule
                for rule in self.rules
                if rule.matches(normalized, transaction_type, account, amount)
            ),
            None,
        )


def match(user, description, transaction_type, account=None, amount=None):
    return RuleSet(user).match(description, transaction_type, account, amount)


def record_hits(rules):
    """Count rules as used, once per use."""
    now = timezone.now()
    for rule in rules:
        CategoryRule.objects.filter(pk=rule.pk).update(
            hits=F("hits") + 1, last_matched_at=now
        )
