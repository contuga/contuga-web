import uuid

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from contuga.models import TimestampModel

from . import constants

MONEY = {"max_digits": 22, "decimal_places": 2}
# Brokers sell fractions of shares, to ten places.
PRECISE = {"max_digits": 28, "decimal_places": 10}


class Portfolio(TimestampModel):
    """What the user holds with one broker. Its cash is in the investment
    accounts linked to it, one per currency."""

    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="portfolios", on_delete=models.CASCADE
    )
    name = models.CharField(_("Name"), max_length=254)
    provider = models.CharField(
        _("Provider"), max_length=20, choices=constants.PROVIDER_CHOICES
    )
    currency = models.ForeignKey(
        "currencies.Currency",
        related_name="portfolios",
        on_delete=models.SET_NULL,
        verbose_name=_("Currency"),
        null=True,
        blank=True,
    )
    # In the portfolio's currency, as of synced_at.
    total = models.DecimalField(_("Total value"), **MONEY, null=True, blank=True)
    cash = models.DecimalField(_("Cash"), **MONEY, null=True, blank=True)
    invested = models.DecimalField(_("Invested"), **MONEY, null=True, blank=True)
    unrealised = models.DecimalField(
        _("Unrealised profit or loss"), **MONEY, null=True, blank=True
    )
    synced_at = models.DateTimeField(_("Updated at"), null=True, blank=True)

    class Meta:
        ordering = ["name", "created_at"]
        verbose_name = _("Portfolio")
        verbose_name_plural = _("Portfolios")

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("investments:detail", kwargs={"pk": self.pk})

    @property
    def is_manual(self):
        return self.provider == constants.MANUAL


class Instrument(TimestampModel):
    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="instruments", on_delete=models.CASCADE
    )
    # As the broker names it, such as AAPL_US_EQ.
    ticker = models.CharField(_("Ticker"), max_length=100)
    name = models.CharField(_("Name"), max_length=254)
    isin = models.CharField(_("ISIN"), max_length=12, blank=True)
    currency_code = models.CharField(_("Currency"), max_length=3)
    sector = models.PositiveSmallIntegerField(
        _("Sector"), choices=constants.SECTOR_CHOICES, null=True, blank=True
    )
    tags = models.ManyToManyField(
        "tags.Tag", related_name="instruments", verbose_name=_("Tags"), blank=True
    )

    class Meta:
        ordering = ["name"]
        verbose_name = _("Instrument")
        verbose_name_plural = _("Instruments")
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "ticker"], name="unique_instrument_ticker_per_owner"
            )
        ]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("investments:instrument", kwargs={"pk": self.pk})


class Trade(TimestampModel):
    """A filled order, or one fill of it. Amounts are in the currency of the
    cash it moved."""

    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True)
    portfolio = models.ForeignKey(
        Portfolio, related_name="trades", on_delete=models.CASCADE
    )
    instrument = models.ForeignKey(
        Instrument, related_name="trades", on_delete=models.CASCADE
    )
    reference = models.CharField(max_length=100, blank=True)
    side = models.CharField(_("Side"), max_length=4, choices=constants.SIDE_CHOICES)
    quantity = models.DecimalField(_("Quantity"), **PRECISE)
    # In the instrument's currency.
    price = models.DecimalField(_("Price"), **PRECISE)
    value = models.DecimalField(_("Value"), **MONEY)
    currency_code = models.CharField(_("Currency"), max_length=3)
    fees = models.DecimalField(_("Fees"), **MONEY, default=0)
    # As the broker reports it, for sales; None when it doesn't.
    realised = models.DecimalField(
        _("Realised profit or loss"), **MONEY, null=True, blank=True
    )
    executed_at = models.DateTimeField(_("Executed at"), db_index=True)
    transaction = models.OneToOneField(
        "transactions.Transaction",
        related_name="trade",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    # Once booked, a deleted transaction isn't booked again.
    booked = models.BooleanField(default=False)

    class Meta:
        ordering = ["-executed_at", "-created_at"]
        verbose_name = _("Trade")
        verbose_name_plural = _("Trades")
        constraints = [
            models.UniqueConstraint(
                fields=["portfolio", "reference"],
                condition=~models.Q(reference=""),
                name="unique_trade_reference_per_portfolio",
            )
        ]

    def __str__(self):
        return (
            f"{self.get_side_display()} {self.quantity.normalize()} {self.instrument}"
        )

    @property
    def is_buy(self):
        return self.side == constants.BUY


class Payment(TimestampModel):
    """A dividend or interest, in the currency it was paid in."""

    uuid = models.UUIDField(default=uuid.uuid4, primary_key=True)
    portfolio = models.ForeignKey(
        Portfolio, related_name="payments", on_delete=models.CASCADE
    )
    # Interest on cash has none.
    instrument = models.ForeignKey(
        Instrument,
        related_name="payments",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    reference = models.CharField(max_length=100, blank=True)
    kind = models.CharField(
        _("Kind"), max_length=10, choices=constants.PAYMENT_KIND_CHOICES
    )
    amount = models.DecimalField(_("Amount"), **MONEY)
    currency_code = models.CharField(_("Currency"), max_length=3)
    # Only when the broker reports it.
    withheld_tax = models.DecimalField(
        _("Withheld tax"), **MONEY, null=True, blank=True
    )
    paid_at = models.DateTimeField(_("Paid at"), db_index=True)
    # Booked as income only for brokers that don't report it as cash.
    transaction = models.OneToOneField(
        "transactions.Transaction",
        related_name="payment",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    booked = models.BooleanField(default=False)

    class Meta:
        ordering = ["-paid_at", "-created_at"]
        verbose_name = _("Payment")
        verbose_name_plural = _("Payments")
        constraints = [
            models.UniqueConstraint(
                fields=["portfolio", "reference"],
                condition=~models.Q(reference=""),
                name="unique_payment_reference_per_portfolio",
            )
        ]

    def __str__(self):
        return f"{self.get_kind_display()} {self.amount} {self.currency_code}"


class Holding(TimestampModel):
    """An instrument held now, as of the portfolio's last sync."""

    portfolio = models.ForeignKey(
        Portfolio, related_name="holdings", on_delete=models.CASCADE
    )
    instrument = models.ForeignKey(
        Instrument, related_name="holdings", on_delete=models.CASCADE
    )
    quantity = models.DecimalField(_("Quantity"), **PRECISE)
    # Both in the instrument's currency.
    average_price = models.DecimalField(_("Average price"), **PRECISE)
    current_price = models.DecimalField(_("Current price"), **PRECISE)
    # In the portfolio's currency.
    unrealised = models.DecimalField(
        _("Unrealised profit or loss"), **MONEY, null=True, blank=True
    )

    class Meta:
        ordering = ["instrument__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["portfolio", "instrument"], name="unique_holding"
            )
        ]

    def __str__(self):
        return f"{self.quantity.normalize()} {self.instrument}"

    @property
    def cost(self):
        return self.quantity * self.average_price

    @property
    def value(self):
        return self.quantity * self.current_price


class Snapshot(models.Model):
    """The portfolio's value at the end of a day."""

    portfolio = models.ForeignKey(
        Portfolio, related_name="snapshots", on_delete=models.CASCADE
    )
    date = models.DateField()
    total = models.DecimalField(**MONEY)
    cash = models.DecimalField(**MONEY)
    invested = models.DecimalField(**MONEY)
    unrealised = models.DecimalField(**MONEY)

    class Meta:
        ordering = ["date"]
        constraints = [
            models.UniqueConstraint(
                fields=["portfolio", "date"], name="unique_snapshot_per_day"
            )
        ]
