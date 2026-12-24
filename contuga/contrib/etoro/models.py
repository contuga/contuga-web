from cryptography.fernet import InvalidToken
from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from contuga import crypto
from contuga.models import TimestampModel

from .client import Client, InvalidCredentials


class Connection(TimestampModel):
    """A user's eToro account, read with their own keys."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        related_name="etoro",
        on_delete=models.CASCADE,
        verbose_name=_("User"),
    )
    encrypted_api_key = models.TextField()
    encrypted_user_key = models.TextField()
    external_id = models.CharField(max_length=64)
    # The [kind, argument] requests the running or interrupted sync has left.
    queue = models.JSONField(default=list)
    # eToro instrument id -> the user's instrument ticker.
    tickers = models.JSONField(default=dict)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    portfolio = models.OneToOneField(
        "investments.Portfolio",
        related_name="etoro",
        on_delete=models.CASCADE,
    )

    class Meta:
        verbose_name = _("eToro connection")
        verbose_name_plural = _("eToro connections")

    def __str__(self):
        return f"eToro ({self.user})"

    def set_keys(self, api_key, user_key):
        self.encrypted_api_key = crypto.encrypt(api_key)
        self.encrypted_user_key = crypto.encrypt(user_key)

    def client(self):
        try:
            return Client(
                crypto.decrypt(self.encrypted_api_key),
                crypto.decrypt(self.encrypted_user_key),
            )
        except InvalidToken as error:
            # Encrypted with a key that is no longer configured.
            raise InvalidCredentials(
                _("The saved keys can't be read. Please enter them again.")
            ) from error
