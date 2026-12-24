from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import validators
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from contuga.contrib.accounts.models import Account
from contuga.contrib.ai import constants as ai_constants
from contuga.contrib.categories.models import Category

from . import constants

UserModel = get_user_model()

RECEIPT_INSTRUCTIONS_MAX_LENGTH = 1000


class Settings(models.Model):
    user = models.OneToOneField(
        UserModel, related_name="settings", on_delete=models.CASCADE, primary_key=True
    )
    default_incomes_category = models.ForeignKey(
        Category,
        related_name="default_usages_for_incomes",
        on_delete=models.SET_NULL,
        verbose_name=_("Default category for incomes"),
        blank=True,
        null=True,
    )
    default_expenditures_category = models.ForeignKey(
        Category,
        related_name="default_usages_for_expenditures",
        on_delete=models.SET_NULL,
        verbose_name=_("Default category for expenditures"),
        blank=True,
        null=True,
    )
    default_account = models.ForeignKey(
        Account,
        related_name="default_usages",
        on_delete=models.SET_NULL,
        verbose_name=_("Default account"),
        blank=True,
        null=True,
    )
    base_currency = models.ForeignKey(
        "currencies.Currency",
        related_name="base_currency_usages",
        on_delete=models.SET_NULL,
        verbose_name=_("Base currency"),
        blank=True,
        null=True,
        help_text=_(
            "Statistics convert totals from your other currencies into this one, "
            "using your exchange rates."
        ),
    )
    transactions_per_page = models.IntegerField(
        _("Transactions per page"),
        default=constants.DEFAULT_TRANSACTIONS_PER_PAGE,
        validators=[validators.MinValueValidator(10)],
    )

    email_reminders = models.BooleanField(
        _("Email reminders"),
        default=False,
        help_text=_(
            "Get an email when a budget is nearly spent or over, and before a "
            "recurring payment is due. You'll see these in the app either way."
        ),
    )
    language = models.CharField(
        _("Email language"),
        max_length=8,
        choices=settings.LANGUAGES,
        default=settings.LANGUAGE_CODE,
    )

    receipt_provider = models.CharField(
        _("Receipt scanning provider"),
        max_length=32,
        choices=ai_constants.PROVIDER_CHOICES,
        blank=True,
        help_text=_("Leave empty to disable receipt scanning."),
    )
    receipt_fill_category = models.BooleanField(
        _("Fill in the category from receipts"),
        default=True,
        help_text=_(
            "Send your expenditure categories to the provider so the category "
            "is suggested from the items on the receipt."
        ),
    )
    receipt_fill_tags = models.BooleanField(
        _("Fill in tags from receipts"),
        default=True,
        help_text=_(
            "Suggest a tag for the shop and tags from your most-used existing "
            "tags. Their names are sent to the provider."
        ),
    )
    receipt_instructions = models.TextField(
        _("Receipt scanning instructions"),
        max_length=RECEIPT_INSTRUCTIONS_MAX_LENGTH,
        blank=True,
        validators=[validators.MaxLengthValidator(RECEIPT_INSTRUCTIONS_MAX_LENGTH)],
        help_text=format_lazy(
            _(
                "Optional preferences for the AI that reads your receipts, up to "
                "{max_length} characters. Examples: "
                "“Restaurants and cafés go to the Eating out category.” "
                "“Write descriptions in English.” "
                "“Ignore deposit and bottle-return lines.”"
            ),
            max_length=RECEIPT_INSTRUCTIONS_MAX_LENGTH,
        ),
    )
    analytics_ai = models.BooleanField(
        _("AI in statistics"),
        default=False,
        help_text=_(
            "Ask questions about your statistics and get charts, or have a period "
            "described in words. Your AI provider is then sent your questions, the "
            "names of your categories, tags and accounts, and totals. It is never "
            "sent single transactions or balances."
        ),
    )
    dividend_tax_rate = models.DecimalField(
        _("Tax rate on dividends"),
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[validators.MinValueValidator(0), validators.MaxValueValidator(100)],
        help_text=_(
            "A percentage. When set, investment reports show the tax due on "
            "dividends, less the tax already withheld. Leave empty to hide it."
        ),
    )
    sale_tax_rate = models.DecimalField(
        _("Tax rate on profits from sales"),
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[validators.MinValueValidator(0), validators.MaxValueValidator(100)],
        help_text=_(
            "A percentage. When set, investment reports show the tax due on "
            "the net profit from sales. Leave empty to hide it."
        ),
    )

    class Meta:
        ordering = ["user"]
        verbose_name = _("User settings")
        verbose_name_plural = _("All user settings")

    def __str__(self):
        return f"Settings of {self.user}"

    def clean(self):
        if (
            self.receipt_provider
            and not self.user.ai_credentials.filter(
                provider=self.receipt_provider
            ).exists()
        ):
            raise ValidationError(
                {
                    "receipt_provider": _(
                        "Add an API key for this provider before enabling it."
                    )
                }
            )

    def get_absolute_url(self):
        return reverse("settings:detail")
