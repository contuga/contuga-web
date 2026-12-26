import uuid
from decimal import ROUND_UP, Decimal

from django.contrib.auth import get_user_model
from django.core import validators
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from contuga.models import TimestampModel

UserModel = get_user_model()

REACHED = "reached"
OVERDUE = "overdue"
SAVING = "saving"
STATUSES = (REACHED, OVERDUE, SAVING)


class Goal(TimestampModel):
    """An amount to save up in an account, whose balance is the progress."""

    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True)
    author = models.ForeignKey(
        UserModel, related_name="goals", on_delete=models.CASCADE
    )
    name = models.CharField(_("Name"), max_length=254)
    # One goal per account, or the same money would count towards several.
    account = models.OneToOneField(
        "accounts.Account",
        related_name="goal",
        on_delete=models.CASCADE,
        verbose_name=_("Account"),
        help_text=_("The account's balance is what you have saved."),
        error_messages={"unique": _("This account already has a goal.")},
    )
    amount = models.DecimalField(
        _("Target amount"),
        max_digits=12,
        decimal_places=2,
        validators=[validators.MinValueValidator(Decimal("0.01"))],
        help_text=_("In the account's currency."),
    )
    date = models.DateField(_("Target date"), blank=True, null=True)

    class Meta:
        # Those without a date last, in every database.
        ordering = [models.F("date").asc(nulls_last=True), "created_at"]
        verbose_name = _("Goal")
        verbose_name_plural = _("Goals")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("goals:list")

    @property
    def saved(self):
        return max(self.account.balance, Decimal("0.00"))

    @property
    def remaining(self):
        return max(self.amount - self.saved, Decimal("0.00"))

    @property
    def ratio(self):
        return self.saved / self.amount * 100

    @property
    def status(self):
        if not self.remaining:
            return REACHED
        if self.date and self.date < timezone.localdate():
            return OVERDUE
        return SAVING

    @property
    def monthly(self):
        """What to put aside each month to get there in time, if there's a date."""
        if not self.date or self.status != SAVING:
            return None

        today = timezone.localdate()
        months = (self.date.year - today.year) * 12 + self.date.month - today.month
        return (self.remaining / max(months, 1)).quantize(
            Decimal("0.01"), rounding=ROUND_UP
        )
