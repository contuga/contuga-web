import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import validators
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from contuga.models import TimestampModel

UserModel = get_user_model()


class Budget(TimestampModel):
    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True)
    author = models.ForeignKey(
        UserModel, related_name="budgets", on_delete=models.CASCADE
    )
    category = models.ForeignKey(
        "categories.Category",
        related_name="budgets",
        on_delete=models.CASCADE,
        verbose_name=_("Category"),
    )
    currency = models.ForeignKey(
        "currencies.Currency",
        related_name="budgets",
        on_delete=models.CASCADE,
        verbose_name=_("Currency"),
    )
    amount = models.DecimalField(
        _("Monthly amount"),
        max_digits=12,
        decimal_places=2,
        validators=[validators.MinValueValidator(Decimal("0.01"))],
    )

    class Meta:
        ordering = ["category__name", "currency__name", "created_at"]
        verbose_name = _("Budget")
        verbose_name_plural = _("Budgets")
        constraints = [
            models.UniqueConstraint(
                fields=["category", "currency"], name="unique_budget_per_currency"
            )
        ]

    def __str__(self):
        return f"{self.category} - {self.currency}"

    def get_absolute_url(self):
        return reverse("budgets:list")
