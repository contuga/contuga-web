from cryptography.fernet import InvalidToken
from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from contuga import crypto
from contuga.models import TimestampModel

from .client import Client, InvalidCredentials


class Connection(TimestampModel):
    """A user's Trading 212 account, read with their own API key."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        related_name="trading212",
        on_delete=models.CASCADE,
        verbose_name=_("User"),
    )
    encrypted_key_id = models.TextField()
    encrypted_secret = models.TextField()
    external_id = models.CharField(max_length=64)
    currency_code = models.CharField(max_length=3)
    # The [kind, query] requests the running or interrupted sync has left.
    queue = models.JSONField(default=list)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    # In the main currency, as of the last sync.
    total = models.DecimalField(max_digits=22, decimal_places=2, null=True)
    free = models.DecimalField(max_digits=22, decimal_places=2, null=True)
    invested = models.DecimalField(max_digits=22, decimal_places=2, null=True)
    profit = models.DecimalField(max_digits=22, decimal_places=2, null=True)

    class Meta:
        verbose_name = _("Trading 212 connection")
        verbose_name_plural = _("Trading 212 connections")

    def __str__(self):
        return f"Trading 212 ({self.user})"

    def set_keys(self, key_id, secret):
        self.encrypted_key_id = crypto.encrypt(key_id)
        self.encrypted_secret = crypto.encrypt(secret)

    def client(self):
        try:
            return Client(
                crypto.decrypt(self.encrypted_key_id),
                crypto.decrypt(self.encrypted_secret),
            )
        except InvalidToken as error:
            # Encrypted with a key that is no longer configured.
            raise InvalidCredentials(
                _("The saved API key can't be read. Please enter it again.")
            ) from error


class LinkedAccount(TimestampModel):
    """The account that receives the transactions in one currency."""

    connection = models.ForeignKey(
        Connection, related_name="linked_accounts", on_delete=models.CASCADE
    )
    currency_code = models.CharField(max_length=3)
    account = models.ForeignKey(
        "accounts.Account", related_name="+", on_delete=models.CASCADE
    )

    class Meta:
        ordering = ["currency_code"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "currency_code"],
                name="unique_trading212_account_per_currency",
            )
        ]


class Entry(TimestampModel):
    """A transaction or dividend as Trading 212 reports it."""

    connection = models.ForeignKey(
        Connection, related_name="entries", on_delete=models.CASCADE
    )
    kind = models.CharField(max_length=20)
    reference = models.CharField(max_length=100)
    type = models.CharField(max_length=50)
    amount = models.DecimalField(max_digits=22, decimal_places=8)
    currency_code = models.CharField(max_length=3)
    occurred_at = models.DateTimeField()
    instrument = models.CharField(max_length=255, blank=True)
    # The import it was offered in. Once that is imported the entry isn't
    # offered again, even if the user left it out or deleted the transaction.
    batch = models.ForeignKey(
        "imports.ImportBatch",
        related_name="+",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )

    class Meta:
        # Saved newest first, so a higher key is older.
        ordering = ["occurred_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "kind", "reference"],
                name="unique_trading212_entry",
            )
        ]
