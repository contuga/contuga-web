from cryptography.fernet import InvalidToken
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from contuga import crypto
from contuga.contrib.ai import constants
from contuga.models import TimestampModel


class AIProviderCredential(TimestampModel):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="ai_credentials",
        on_delete=models.CASCADE,
        verbose_name=_("User"),
    )
    provider = models.CharField(
        _("Provider"), max_length=32, choices=constants.PROVIDER_CHOICES
    )
    encrypted_api_key = models.TextField(_("Encrypted API key"), blank=True)
    model = models.CharField(_("Model"), max_length=128, blank=True)
    base_url = models.URLField(_("Base URL"), max_length=500, blank=True)
    last_verified_at = models.DateTimeField(
        _("Last verified at"), null=True, blank=True
    )

    class Meta:
        ordering = ["user", "provider"]
        verbose_name = _("AI provider credential")
        verbose_name_plural = _("AI provider credentials")
        constraints = [
            models.UniqueConstraint(
                fields=["user", "provider"], name="unique_credential_per_provider"
            )
        ]

    def __str__(self):
        return f"{self.get_provider_display()} ({self.user})"

    @property
    def api_key(self):
        if not self.encrypted_api_key:
            return ""
        return crypto.decrypt(self.encrypted_api_key)

    def set_api_key(self, raw_key):
        self.encrypted_api_key = crypto.encrypt(raw_key) if raw_key else ""

    @property
    def masked_key(self):
        try:
            key = self.api_key
        except InvalidToken:
            # Encrypted with a key that is no longer configured; the user has
            # to enter the key again.
            return _("Unreadable, please enter the key again")
        if not key:
            return ""
        return "••••" + key[-4:]

    def clean(self):
        errors = {}
        if self.provider == constants.OPENAI_COMPATIBLE:
            if not self.base_url:
                errors["base_url"] = _("The base URL is required for this provider.")
            if not self.model:
                errors["model"] = _("The model is required for this provider.")
        else:
            if self.base_url:
                errors["base_url"] = _(
                    "The base URL can only be set for OpenAI-compatible providers."
                )
            if not self.encrypted_api_key:
                errors["api_key"] = _("The API key is required for this provider.")
        if errors:
            raise ValidationError(errors)


class MerchantCategoryRule(TimestampModel):
    """The category a user last saved for a shop's scanned receipt.

    Applied before the provider's category suggestion on the next scan.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="merchant_category_rules",
        on_delete=models.CASCADE,
        verbose_name=_("User"),
    )
    merchant = models.CharField(_("Merchant"), max_length=100)
    category = models.ForeignKey(
        "categories.Category",
        related_name="merchant_category_rules",
        on_delete=models.CASCADE,
        verbose_name=_("Category"),
    )

    class Meta:
        ordering = ["user", "merchant"]
        verbose_name = _("Merchant category rule")
        verbose_name_plural = _("Merchant category rules")
        constraints = [
            models.UniqueConstraint(
                fields=["user", "merchant"], name="unique_rule_per_merchant"
            )
        ]

    def __str__(self):
        return f"{self.merchant} → {self.category}"
