import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import validators
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from contuga.models import TimestampModel

UserModel = get_user_model()


class Currency(TimestampModel):
    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True)
    name = models.CharField(_("Name"), max_length=254)
    code = models.CharField(_("ISO code"), max_length=3, blank=True)
    nominal = models.PositiveSmallIntegerField(_("Nominal"), default=1)
    author = models.ForeignKey(
        UserModel, related_name="currencies", on_delete=models.CASCADE
    )

    class Meta:
        ordering = ["name", "code", "created_at"]
        verbose_name = _("Currency")
        verbose_name_plural = _("Currencies")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("currencies:detail", kwargs={"pk": self.pk})

    @property
    def representation(self):
        return self.code or self.name

    def latest_transactions(self, count=20):
        return self.transactions.all()[:count]


class ExchangeRate(TimestampModel):
    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True)
    author = models.ForeignKey(
        UserModel, related_name="exchange_rates", on_delete=models.CASCADE
    )
    from_currency = models.ForeignKey(
        Currency,
        related_name="rates_from",
        on_delete=models.CASCADE,
        verbose_name=_("From"),
    )
    to_currency = models.ForeignKey(
        Currency,
        related_name="rates_to",
        on_delete=models.CASCADE,
        verbose_name=_("To"),
    )
    rate = models.DecimalField(
        _("Rate"),
        # Ten decimals keep weak currencies precise: 1 IDR = 0.0000501127 EUR.
        max_digits=20,
        decimal_places=10,
        validators=[validators.MinValueValidator(Decimal("0.0000000001"))],
        help_text=_("How much one unit of the first currency is worth in the second."),
    )
    date = models.DateField(_("Date"), default=timezone.localdate)

    class Meta:
        ordering = ["-date", "from_currency__name", "to_currency__name"]
        verbose_name = _("Exchange rate")
        verbose_name_plural = _("Exchange rates")
        constraints = [
            models.UniqueConstraint(
                fields=["from_currency", "to_currency", "date"],
                name="unique_exchange_rate_per_day",
            ),
            models.CheckConstraint(
                condition=~models.Q(from_currency=models.F("to_currency")),
                name="exchange_rate_between_different_currencies",
            ),
        ]

    def __str__(self):
        return f"1 {self.from_currency} = {self.display_rate} {self.to_currency}"

    @property
    def display_rate(self):
        """The rate without trailing zeros: 0.5 rather than 0.5000000000."""
        return format(self.rate.normalize(), "f")
