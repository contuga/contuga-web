from collections import Counter, defaultdict
from dataclasses import dataclass

from django.db import transaction as db_transaction
from django.db.models import Case, F, IntegerField, Value, When
from django.utils import timezone

from contuga.contrib.transactions.models import Transaction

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
    for pk, count in Counter(rule.pk for rule in rules).items():
        CategoryRule.objects.filter(pk=pk).update(
            hits=F("hits") + count, last_matched_at=now
        )


def candidates(user, date_from=None, date_to=None, replace=False):
    """The transactions the rules may change, transfers and trades
    excepted: only uncategorised ones unless replace is set."""
    transactions = (
        Transaction.objects.filter(
            author=user,
            expenditure_counterpart__isnull=True,
            income_counterpart__isnull=True,
            trade__isnull=True,
        )
        .exclude(description="")
        .select_related("account", "category")
        .prefetch_related("tags")
        .order_by("-date", "-created_at")
    )
    if date_from:
        transactions = transactions.filter(date__gte=date_from)
    if date_to:
        transactions = transactions.filter(date__lte=date_to)
    if not replace:
        transactions = transactions.filter(category__isnull=True)
    return transactions


@dataclass
class Change:
    transaction: Transaction
    rule: CategoryRule
    new_tags: list


def plan(user, transactions):
    """What the user's rules would change in the transactions: a category
    and any of the rule's tags the transaction lacks."""
    rule_set = RuleSet(user)
    changes = []
    for transaction in transactions:
        rule = rule_set.match(
            transaction.description,
            transaction.type,
            account=transaction.account,
            amount=transaction.amount,
        )
        if rule is None:
            continue
        has = {tag.pk for tag in transaction.tags.all()}
        new_tags = [tag for tag in rule.tags.all() if tag.pk not in has]
        if rule.category_id != transaction.category_id or new_tags:
            changes.append(Change(transaction, rule, new_tags))
    return changes


@db_transaction.atomic
def apply(changes):
    by_category = defaultdict(list)
    for change in changes:
        by_category[change.rule.category_id].append(change.transaction.pk)
    for category_id, pks in by_category.items():
        Transaction.objects.filter(pk__in=pks).update(category_id=category_id)

    Transaction.tags.through.objects.bulk_create(
        [
            Transaction.tags.through(transaction_id=change.transaction.pk, tag=tag)
            for change in changes
            for tag in change.new_tags
        ],
        ignore_conflicts=True,
    )
    record_hits(change.rule for change in changes)


def next_priority(user):
    """After the user's last manual rule."""
    last = (
        CategoryRule.objects.filter(author=user, source=CategoryRule.MANUAL)
        .order_by("-priority")
        .values_list("priority", flat=True)
        .first()
    )
    return 0 if last is None else last + 1


def move(rule, step):
    """Moves a manual rule up (-1) or down (+1) among the user's manual
    rules, renumbering them so the priorities stay unique."""
    ordered = list(
        CategoryRule.objects.filter(author=rule.author_id, source=CategoryRule.MANUAL)
    )
    index = next(i for i, other in enumerate(ordered) if other.pk == rule.pk)
    target = index + step
    if not 0 <= target < len(ordered):
        return
    ordered[index], ordered[target] = ordered[target], ordered[index]
    for priority, other in enumerate(ordered):
        if other.priority != priority:
            CategoryRule.objects.filter(pk=other.pk).update(priority=priority)
