import datetime
from decimal import Decimal
from unittest import mock

from django.test import TestCase

from contuga.contrib.categories.constants import ALL, EXPENDITURE, INCOME
from contuga.mixins import TestMixin

from ..extractors.base import ParsedReceipt
from ..suggestions import build_form_suggestion, get_category_choices

TODAY = datetime.date(2026, 11, 28)


def receipt(**kwargs):
    return ParsedReceipt(**kwargs)


@mock.patch("django.utils.timezone.localdate", return_value=TODAY)
class BuildFormSuggestionTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.bgn = self.create_currency(name="Lev", code="BGN")
        self.eur = self.create_currency(name="Euro", code="EUR")
        self.currency = self.bgn
        self.settings = self.user.settings

    def suggest(self, **kwargs):
        return build_form_suggestion(self.user, receipt(**kwargs))

    # --- Type and amount -------------------------------------------------------

    def test_empty_receipt(self, localdate):
        self.assertEqual(
            self.suggest(), {"fields": {"type": "expenditure"}, "warnings": []}
        )

    def test_amount(self, localdate):
        result = self.suggest(total=Decimal("12.3"))
        self.assertEqual(result["fields"]["amount"], "12.30")
        self.assertEqual(
            self.suggest(total=Decimal("0.005"))["fields"]["amount"], "0.01"
        )
        self.assertEqual(
            self.suggest(total=Decimal("999999.99"))["fields"]["amount"], "999999.99"
        )
        self.assertEqual(result["warnings"], [])

    def test_amount_bounds(self, localdate):
        for total in ("0", "-5", "0.004", "1000000", "2500000.50"):
            with self.subTest(total=total):
                result = self.suggest(total=Decimal(total))
                self.assertNotIn("amount", result["fields"])
                self.assertEqual(len(result["warnings"]), 1)

    # --- Date ------------------------------------------------------------------

    def test_date(self, localdate):
        for date in (
            TODAY,
            TODAY + datetime.timedelta(days=1),
            datetime.date(2024, 11, 28),
            datetime.date(2025, 6, 1),
        ):
            with self.subTest(date=date):
                result = self.suggest(date=date)
                self.assertEqual(result["fields"]["date"], date.isoformat())
                self.assertEqual(result["warnings"], [])

    def test_date_bounds(self, localdate):
        for date in (
            TODAY + datetime.timedelta(days=2),
            datetime.date(2024, 11, 27),
            datetime.date(1999, 1, 1),
        ):
            with self.subTest(date=date):
                result = self.suggest(date=date)
                self.assertNotIn("date", result["fields"])
                self.assertEqual(len(result["warnings"]), 1)

    def test_date_bounds_use_local_date(self, localdate):
        localdate.return_value = datetime.date(2028, 2, 29)
        self.assertIn("date", self.suggest(date=datetime.date(2026, 2, 28))["fields"])
        self.assertNotIn(
            "date", self.suggest(date=datetime.date(2026, 2, 27))["fields"]
        )
        self.assertIn("date", self.suggest(date=datetime.date(2028, 3, 1))["fields"])

    # --- Category --------------------------------------------------------------

    def test_category(self, localdate):
        for transaction_type in (ALL, EXPENDITURE):
            with self.subTest(transaction_type=transaction_type):
                category = self.create_category(transaction_type=transaction_type)
                result = self.suggest(category_id=str(category.pk))
                self.assertEqual(result["fields"]["category"], str(category.pk))
                self.assertEqual(result["warnings"], [])

    def test_income_only_category_is_rejected(self, localdate):
        income = self.create_category(transaction_type=INCOME)
        result = self.suggest(category_id=str(income.pk))
        self.assertNotIn("category", result["fields"])
        self.assertEqual(len(result["warnings"]), 1)

    def test_other_users_category_is_ignored(self, localdate):
        other = self.create_user(email="other@example.com")
        category = self.create_category(author=other)
        result = self.suggest(category_id=str(category.pk))
        self.assertNotIn("category", result["fields"])
        self.assertEqual(len(result["warnings"]), 1)

    def test_invalid_category_id(self, localdate):
        for category_id in ("not-a-uuid", "12", "00000000-0000-0000-0000-000000000000"):
            with self.subTest(category_id=category_id):
                result = self.suggest(category_id=category_id)
                self.assertNotIn("category", result["fields"])
                self.assertEqual(len(result["warnings"]), 1)

    def test_falls_back_to_default_category(self, localdate):
        default = self.create_category(name="Default", transaction_type=EXPENDITURE)
        self.settings.default_expenditures_category = default
        self.settings.save()

        result = self.suggest()
        self.assertEqual(result["fields"]["category"], str(default.pk))
        self.assertEqual(result["warnings"], [])

        result = self.suggest(category_id="not-a-uuid")
        self.assertEqual(result["fields"]["category"], str(default.pk))
        self.assertEqual(len(result["warnings"]), 1)

    def test_default_category_must_be_for_expenditures(self, localdate):
        income = self.create_category(transaction_type=INCOME)
        self.settings.default_expenditures_category = income
        self.settings.save()
        self.assertNotIn("category", self.suggest()["fields"])

    def test_category_choices(self, localdate):
        self.user.categories.all().delete()  # Drop the default categories.
        food = self.create_category(name="Food", transaction_type=EXPENDITURE)
        any_type = self.create_category(name="Any", transaction_type=ALL)
        self.create_category(name="Salary", transaction_type=INCOME)
        self.create_category(name="Theirs", author=self.create_user(email="o@e.com"))
        self.assertEqual(
            get_category_choices(self.user),
            [(str(any_type.pk), "Any"), (str(food.pk), "Food")],
        )

    # --- Account ---------------------------------------------------------------

    def test_default_account_with_matching_currency(self, localdate):
        default = self.create_account(name="Wallet", currency=self.bgn)
        self.create_account(name="A first BGN account", currency=self.bgn)
        self.settings.default_account = default
        self.settings.save()

        result = self.suggest(currency_code="bgn")
        self.assertEqual(result["fields"]["account"], str(default.pk))
        self.assertEqual(result["warnings"], [])

    def test_first_active_account_in_the_currency(self, localdate):
        default = self.create_account(name="Wallet", currency=self.bgn)
        self.create_account(name="A inactive EUR", currency=self.eur, is_active=False)
        euro_b = self.create_account(name="B euros", currency=self.eur)
        self.create_account(name="C euros", currency=self.eur)
        self.settings.default_account = default
        self.settings.save()

        result = self.suggest(currency_code="EUR")
        self.assertEqual(result["fields"]["account"], str(euro_b.pk))
        self.assertEqual(result["warnings"], [])

    def test_other_users_accounts_are_ignored(self, localdate):
        other = self.create_user(email="other@example.com")
        other_eur = self.create_currency(name="Euro", code="EUR", author=other)
        self.create_account(name="Theirs", currency=other_eur, owner=other)
        result = self.suggest(currency_code="EUR")
        self.assertNotIn("account", result["fields"])
        self.assertEqual(len(result["warnings"]), 1)

    def test_default_account_when_currency_does_not_match(self, localdate):
        default = self.create_account(name="Wallet", currency=self.bgn)
        self.settings.default_account = default
        self.settings.save()

        result = self.suggest(currency_code="USD")
        self.assertEqual(result["fields"]["account"], str(default.pk))
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("USD", result["warnings"][0])

    def test_default_account_without_currency(self, localdate):
        default = self.create_account(name="Wallet", currency=self.bgn)
        self.settings.default_account = default
        self.settings.save()
        result = self.suggest()
        self.assertEqual(result["fields"]["account"], str(default.pk))
        self.assertEqual(result["warnings"], [])

    def test_inactive_default_account_is_skipped(self, localdate):
        default = self.create_account(name="Old", currency=self.eur, is_active=False)
        self.settings.default_account = default
        self.settings.save()

        self.assertNotIn("account", self.suggest()["fields"])
        result = self.suggest(currency_code="EUR")
        self.assertNotIn("account", result["fields"])

        active = self.create_account(name="New", currency=self.eur)
        result = self.suggest(currency_code="EUR")
        self.assertEqual(result["fields"]["account"], str(active.pk))

    def test_no_account_at_all(self, localdate):
        result = self.suggest(currency_code="EUR")
        self.assertNotIn("account", result["fields"])
        self.assertEqual(len(result["warnings"]), 1)

    # --- Description -----------------------------------------------------------

    def test_description(self, localdate):
        self.assertEqual(
            self.suggest(merchant="Lidl", description="Bread and milk")["fields"][
                "description"
            ],
            "Lidl - Bread and milk",
        )
        self.assertEqual(
            self.suggest(merchant="Lidl", description="Lidl: bread")["fields"][
                "description"
            ],
            "Lidl: bread",
        )
        self.assertEqual(self.suggest(merchant="Lidl")["fields"]["description"], "Lidl")
        self.assertEqual(
            self.suggest(description="Bread")["fields"]["description"], "Bread"
        )
        self.assertNotIn("description", self.suggest()["fields"])

    def test_description_is_trimmed(self, localdate):
        result = self.suggest(merchant="M" * 600, description="D" * 600)
        self.assertEqual(len(result["fields"]["description"]), 1000)

    # --- Everything together -------------------------------------------------

    def test_full_receipt(self, localdate):
        account = self.create_account(name="Cash EUR", currency=self.eur)
        category = self.create_category(name="Food", transaction_type=EXPENDITURE)
        result = self.suggest(
            merchant="Billa",
            date=datetime.date(2026, 11, 27),
            total=Decimal("23.4"),
            currency_code="EUR",
            category_id=str(category.pk),
            description="Groceries",
            confidence=0.9,
        )
        self.assertEqual(
            result,
            {
                "fields": {
                    "type": "expenditure",
                    "amount": "23.40",
                    "date": "2026-11-27",
                    "account": str(account.pk),
                    "category": str(category.pk),
                    "description": "Billa - Groceries",
                },
                "warnings": [],
            },
        )
