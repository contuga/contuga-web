from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import models
from django.urls import reverse
from django.utils.formats import date_format, number_format
from django.utils.translation import gettext_lazy as _

UserModel = get_user_model()

BUDGET_NEARLY_SPENT = "budget_nearly_spent"
BUDGET_OVER = "budget_over"
PAYMENT_DUE = "payment_due"

KIND_CHOICES = (
    (BUDGET_NEARLY_SPENT, _("Budget nearly spent")),
    (BUDGET_OVER, _("Budget over")),
    (PAYMENT_DUE, _("Payment due")),
)


class Notification(models.Model):
    user = models.ForeignKey(
        UserModel, related_name="notifications", on_delete=models.CASCADE
    )
    kind = models.CharField(max_length=32, choices=KIND_CHOICES)
    # What the notice is about, so it's created once: a budget and month,
    # or a payment and its due date.
    key = models.CharField(max_length=255)
    # Names and amounts rather than text, so a notice is shown in the
    # reader's language.
    data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    emailed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "kind", "key"], name="unique_notification"
            )
        ]

    def __str__(self):
        return f"{self.kind} {self.key} for {self.user}"

    def title(self):
        return self.get_kind_display()

    def message(self):
        """The notice in the active language."""
        data = self.data
        if self.kind == PAYMENT_DUE:
            return _("%(description)s: %(amount)s %(currency)s due on %(date)s.") % {
                "description": data["description"],
                "amount": _number(data["amount"]),
                "currency": data["currency"],
                "date": date_format(
                    date.fromisoformat(data["due"]), "SHORT_DATE_FORMAT"
                ),
            }

        values = {
            "category": data["category"],
            "spent": _number(data["spent"]),
            "amount": _number(data["amount"]),
            "currency": data["currency"],
            "ratio": number_format(Decimal(data["ratio"]), 1),
            "month": date_format(date.fromisoformat(data["month"]), "F Y"),
        }
        if self.kind == BUDGET_OVER:
            return (
                _(
                    "%(category)s is over budget for %(month)s: %(spent)s of "
                    "%(amount)s %(currency)s (%(ratio)s%%)."
                )
                % values
            )
        return (
            _(
                "%(category)s is nearly spent for %(month)s: %(spent)s of "
                "%(amount)s %(currency)s (%(ratio)s%%)."
            )
            % values
        )

    def get_absolute_url(self):
        if self.kind == PAYMENT_DUE:
            return f"{reverse('analytics:list')}?tab=recurring"
        return reverse("budgets:list")


def _number(amount):
    return number_format(Decimal(amount), 2, force_grouping=True)
