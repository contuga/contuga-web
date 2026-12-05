from datetime import date

from django.utils.translation import gettext_lazy as _

DAYS = "days"
MONTHS = "months"

REPORT_UNIT_CHOICES = ((DAYS, _("Days")), (MONTHS, _("Months")))

ACCOUNTS = "accounts"
CATEGORIES = "categories"

GROUPING_CHOICES = ((ACCOUNTS, _("Accounts")), (CATEGORIES, _("Categories")))

# The project started in January 2019, so there can't be earlier transactions.
MIN_DATE = date(year=2019, month=1, day=1)
