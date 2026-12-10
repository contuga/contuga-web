from django.contrib.auth import get_user_model
from django.db import models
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
