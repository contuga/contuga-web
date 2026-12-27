import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from contuga.models import TimestampModel

from .names import CURRENCY_NAMES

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


def round_rate(rate):
    """Six significant digits, however weak the currency: 0.921999 for USD in
    EUR, 0.0000501127 for IDR."""
    places = max(0, 5 - rate.adjusted())
    rounded = Decimal(format(rate, f".{places}f"))
    # normalize() would drop the zeros of a whole number: 1E+2.
    return Decimal(format(rounded.normalize(), "f")) if places else rounded


class ExchangeRate(models.Model):
    """What a currency was worth in euro on a day, according to BNB. There is
    one copy for all users, so it has an ISO code instead of a Currency."""

    code = models.CharField(_("ISO code"), max_length=3)
    date = models.DateField(_("Date"))
    rate = models.DecimalField(
        _("Rate"),
        max_digits=24,
        decimal_places=14,
        help_text=_("How much one unit is worth in euro."),
    )

    class Meta:
        ordering = ["-date", "code"]
        verbose_name = _("Exchange rate")
        verbose_name_plural = _("Exchange rates")
        constraints = [
            models.UniqueConstraint(
                fields=["code", "date"], name="unique_exchange_rate_per_day"
            ),
        ]

    def __str__(self):
        return f"1 {self.code} = {self.display_rate} EUR"

    @property
    def name(self):
        return CURRENCY_NAMES.get(self.code, self.code)

    @property
    def display_rate(self):
        return format(round_rate(self.rate), "f")
