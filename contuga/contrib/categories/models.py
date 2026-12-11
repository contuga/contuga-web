import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from contuga.models import TimestampModel

from . import constants

UserModel = get_user_model()


class Category(TimestampModel):
    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True)
    name = models.CharField(_("Name"), max_length=254)
    author = models.ForeignKey(
        UserModel, related_name="categories", on_delete=models.CASCADE
    )
    transaction_type = models.CharField(
        _("Transaction type"),
        max_length=254,
        default=constants.ALL,
        choices=constants.TRANSACTION_TYPE_CHOICES,
        help_text=_("Select which transaction type this category will be used for."),
    )
    description = models.CharField(_("Description"), max_length=1000, blank=True)

    class Meta:
        ordering = ["name", "created_at"]
        verbose_name = _("Category")
        verbose_name_plural = _("Categories")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("categories:detail", kwargs={"pk": self.pk})

    def latest_transactions(self, count=20):
        return self.transactions.all()[:count]


def normalize_text(text):
    """So that "LIDL  Sofia " and "lidl sofia" compare equal; casefold also
    handles Cyrillic."""
    return " ".join((text or "").split()).casefold()


class CategoryRule(TimestampModel):
    """Picks a category, and optionally tags, for a transaction from its
    description. Manual rules are written by the user; learned ones come from
    the categories saved for scanned receipts."""

    CONTAINS = "contains"
    STARTS_WITH = "starts_with"
    EQUALS = "equals"
    MATCH_TYPE_CHOICES = (
        (CONTAINS, _("Contains")),
        (STARTS_WITH, _("Starts with")),
        (EQUALS, _("Equals")),
    )

    MANUAL = "manual"
    LEARNED = "learned"
    SOURCE_CHOICES = ((MANUAL, _("Manual")), (LEARNED, _("Learned")))

    author = models.ForeignKey(
        UserModel, related_name="category_rules", on_delete=models.CASCADE
    )
    pattern = models.CharField(
        _("Description text"),
        max_length=100,
        help_text=_("Plain text, compared ignoring case and extra spaces."),
    )
    match_type = models.CharField(
        _("Match"), max_length=16, choices=MATCH_TYPE_CHOICES, default=CONTAINS
    )
    transaction_type = models.CharField(
        _("Transaction type"),
        max_length=16,
        choices=constants.TRANSACTION_TYPE_CHOICES,
        default=constants.EXPENDITURE,
    )
    account = models.ForeignKey(
        "accounts.Account",
        related_name="category_rules",
        on_delete=models.CASCADE,
        verbose_name=_("Only for account"),
        blank=True,
        null=True,
    )
    amount_min = models.DecimalField(
        _("Amount from"), max_digits=12, decimal_places=2, blank=True, null=True
    )
    amount_max = models.DecimalField(
        _("Amount to"), max_digits=12, decimal_places=2, blank=True, null=True
    )
    category = models.ForeignKey(
        Category,
        related_name="rules",
        on_delete=models.CASCADE,
        verbose_name=_("Category"),
    )
    tags = models.ManyToManyField(
        "tags.Tag", related_name="category_rules", verbose_name=_("Tags"), blank=True
    )
    priority = models.PositiveIntegerField(_("Priority"), default=0)
    is_enabled = models.BooleanField(_("Enabled"), default=True)
    source = models.CharField(
        max_length=16, choices=SOURCE_CHOICES, default=MANUAL, editable=False
    )
    hits = models.PositiveIntegerField(default=0, editable=False)
    last_matched_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["priority", "created_at"]
        verbose_name = _("Category rule")
        verbose_name_plural = _("Category rules")
        constraints = [
            models.UniqueConstraint(
                fields=["author", "pattern"],
                condition=models.Q(source="learned"),
                name="unique_learned_rule_per_pattern",
            )
        ]

    def __str__(self):
        return f"{self.get_match_type_display()} {self.pattern!r} → {self.category}"

    def get_absolute_url(self):
        return reverse("categories:rules")

    def clean(self):
        errors = {}
        if not normalize_text(self.pattern):
            errors["pattern"] = _("Enter some text to match.")
        if (
            self.amount_min is not None
            and self.amount_max is not None
            and self.amount_min > self.amount_max
        ):
            errors["amount_max"] = _("This has to be at least the amount from.")
        if self.category_id and not self.category_fits():
            errors["category"] = _(
                "This category is for a different transaction type than the rule."
            )
        if errors:
            raise ValidationError(errors)

    def category_fits(self):
        if self.category.transaction_type == constants.ALL:
            return True
        return self.category.transaction_type == self.transaction_type

    def matches(self, normalized_description, transaction_type, account, amount):
        """Whether the rule applies; the description must already be
        normalised with normalize_text."""
        if self.transaction_type not in (constants.ALL, transaction_type):
            return False
        # The category's type can change after the rule was made.
        if self.category.transaction_type not in (constants.ALL, transaction_type):
            return False
        if self.account_id and (account is None or account.pk != self.account_id):
            return False
        if self.amount_min is not None and (amount is None or amount < self.amount_min):
            return False
        if self.amount_max is not None and (amount is None or amount > self.amount_max):
            return False

        pattern = normalize_text(self.pattern)
        if self.match_type == self.EQUALS:
            return normalized_description == pattern
        if self.match_type == self.STARTS_WITH:
            return normalized_description.startswith(pattern)
        return pattern in normalized_description
