import datetime
from decimal import Decimal
from unittest import mock

from django.conf import settings
from django.test import TestCase
from django.utils import translation

from contuga.contrib.accounts.models import Account
from contuga.contrib.categories.constants import ALL, EXPENDITURE, INCOME
from contuga.contrib.categories.models import CategoryRule
from contuga.mixins import TestMixin

from ..extractors.base import ParsedReceipt
from ..suggestions import (
    build_form_suggestion,
    build_receipt_context,
    get_category_choices,
)

TODAY = datetime.date(2026, 11, 28)


def receipt(**kwargs):
    return ParsedReceipt(**kwargs)


def learn(user, merchant, category):
    return CategoryRule.objects.create(
        author=user,
        pattern=merchant,
        match_type=CategoryRule.EQUALS,
        category=category,
        source=CategoryRule.LEARNED,
    )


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
        food = self.create_category(
            name="Food", transaction_type=EXPENDITURE, description="Groceries"
        )
        any_type = self.create_category(
            name="Any", transaction_type=ALL, description=""
        )
        self.create_category(name="Salary", transaction_type=INCOME)
        self.create_category(name="Theirs", author=self.create_user(email="o@e.com"))
        self.assertEqual(
            get_category_choices(self.user),
            [(str(any_type.pk), "Any", ""), (str(food.pk), "Food", "Groceries")],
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

    # --- What was hard to read -----------------------------------------------

    def test_unreadable_fields_are_explained(self, localdate):
        result = self.suggest(merchant="Billa", unreadable=("total", "date", "tags"))
        self.assertEqual(len(result["warnings"]), 2)
        self.assertIn("total couldn't be read", result["warnings"][0])
        self.assertIn("date couldn't be read", result["warnings"][1])
        self.assertEqual(result["fields"]["description"], "Billa")

    def test_low_confidence_asks_for_a_check(self, localdate):
        self.assertIn("hard to read", self.suggest(confidence=0.4)["warnings"][0])
        self.assertEqual(self.suggest(confidence=0.7)["warnings"], [])
        self.assertEqual(self.suggest(confidence=None)["warnings"], [])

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
                    "receipt_merchant": "Billa",
                    "description": "Billa - Groceries",
                },
                "warnings": [],
            },
        )


@mock.patch("django.utils.timezone.localdate", return_value=TODAY)
class TagSuggestionTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.settings = self.user.settings

    def suggest(self, **kwargs):
        return build_form_suggestion(self.user, receipt(**kwargs))

    def test_new_merchant_tag_is_used_as_is(self, localdate):
        fields = self.suggest(merchant_tag="Lidl")["fields"]
        self.assertEqual(fields["tags"], ["Lidl"])

    def test_merchant_tag_reuses_an_existing_tag_case_insensitively(self, localdate):
        self.create_tag(name="Lidl")
        for spelling in ("LIDL", "lidl", "Lidl"):
            with self.subTest(spelling=spelling):
                fields = self.suggest(merchant_tag=spelling)["fields"]
                self.assertEqual(fields["tags"], ["Lidl"])

    def test_merchant_tag_ignores_other_users_tags(self, localdate):
        other = self.create_user(email="other@example.com")
        self.create_tag(name="Lidl", author=other)
        fields = self.suggest(merchant_tag="LIDL")["fields"]
        self.assertEqual(fields["tags"], ["LIDL"])

    def test_suggested_tags_must_exist(self, localdate):
        self.create_tag(name="household")
        fields = self.suggest(tags=("household", "invented"))["fields"]
        self.assertEqual(fields["tags"], ["household"])

    def test_suggested_tags_use_the_exact_spelling_of_the_existing_tag(self, localdate):
        self.create_tag(name="Kids")
        fields = self.suggest(tags=("kids",))["fields"]
        self.assertEqual(fields["tags"], ["Kids"])

    def test_other_users_tags_are_dropped(self, localdate):
        other = self.create_user(email="other@example.com")
        self.create_tag(name="secret", author=other)
        self.assertNotIn("tags", self.suggest(tags=("secret",))["fields"])

    def test_tags_are_deduplicated_with_the_merchant_tag(self, localdate):
        self.create_tag(name="Lidl")
        self.create_tag(name="household")
        fields = self.suggest(
            merchant_tag="LIDL", tags=("lidl", "household", "HOUSEHOLD")
        )["fields"]
        self.assertEqual(fields["tags"], ["Lidl", "household"])

    def test_at_most_three_suggested_tags(self, localdate):
        names = ["a", "b", "c", "d", "e"]
        for name in names:
            self.create_tag(name=name)
        fields = self.suggest(tags=tuple(names))["fields"]
        self.assertEqual(fields["tags"], ["a", "b", "c"])
        fields = self.suggest(merchant_tag="Shop", tags=tuple(names))["fields"]
        self.assertEqual(fields["tags"], ["Shop", "a", "b", "c"])

    def test_no_tags(self, localdate):
        self.assertNotIn("tags", self.suggest()["fields"])

    def test_nothing_is_filled_when_the_setting_is_off(self, localdate):
        self.create_tag(name="household")
        self.settings.receipt_fill_tags = False
        self.settings.save()
        fields = self.suggest(merchant_tag="Lidl", tags=("household",))["fields"]
        self.assertNotIn("tags", fields)


@mock.patch("django.utils.timezone.localdate", return_value=TODAY)
class CategorySettingTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.category = self.create_category(transaction_type=EXPENDITURE)
        self.default = self.create_category(
            name="Default", transaction_type=EXPENDITURE
        )
        self.settings = self.user.settings
        self.settings.default_expenditures_category = self.default
        self.settings.save()

    def suggest(self, **kwargs):
        return build_form_suggestion(self.user, receipt(**kwargs))

    def test_on(self, localdate):
        fields = self.suggest(category_id=str(self.category.pk))["fields"]
        self.assertEqual(fields["category"], str(self.category.pk))

    def test_off_leaves_the_category_untouched(self, localdate):
        self.settings.receipt_fill_category = False
        self.settings.save()
        result = self.suggest(category_id=str(self.category.pk))
        self.assertNotIn("category", result["fields"])
        self.assertEqual(result["warnings"], [])
        self.assertNotIn("category", self.suggest()["fields"])

    def test_off_ignores_learned_categories(self, localdate):
        learn(self.user, "lidl", self.category)
        self.settings.receipt_fill_category = False
        self.settings.save()
        fields = self.suggest(merchant="Lidl")["fields"]
        self.assertNotIn("category", fields)
        self.assertNotIn("receipt_merchant", fields)

    def test_learned_category_wins(self, localdate):
        learned = self.create_category(name="Learned", transaction_type=EXPENDITURE)
        learn(self.user, "lidl", learned)
        result = self.suggest(merchant="LIDL  ", category_id=str(self.category.pk))
        self.assertEqual(result["fields"]["category"], str(learned.pk))
        self.assertEqual(result["fields"]["receipt_merchant"], "LIDL")
        self.assertEqual(result["warnings"], [])

    def test_merchant_tag_is_the_key(self, localdate):
        learned = self.create_category(name="Learned", transaction_type=EXPENDITURE)
        learn(self.user, "lidl", learned)
        fields = self.suggest(
            merchant="LIDL BULGARIA EOOD",
            merchant_tag="Lidl",
            category_id=str(self.category.pk),
        )["fields"]
        self.assertEqual(fields["category"], str(learned.pk))
        self.assertEqual(fields["receipt_merchant"], "Lidl")

    def test_learned_category_no_longer_for_expenditures_is_ignored(self, localdate):
        income = self.create_category(name="Income", transaction_type=INCOME)
        learn(self.user, "lidl", income)
        fields = self.suggest(merchant="Lidl", category_id=str(self.category.pk))[
            "fields"
        ]
        self.assertEqual(fields["category"], str(self.category.pk))

    def test_no_merchant_no_key(self, localdate):
        self.assertNotIn("receipt_merchant", self.suggest()["fields"])


@mock.patch("django.utils.timezone.localdate", return_value=TODAY)
class ReceiptContextTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.user.categories.all().delete()  # Drop the default categories.
        self.eur = self.create_currency(name="Euro", code="EUR")
        self.usd = self.create_currency(name="Dollar", code="USD")
        self.currency = self.eur
        self.settings = self.user.settings

    def context(self):
        return build_receipt_context(self.user)

    def test_hints(self, localdate):
        context = self.context()
        self.assertEqual(context.language, "en")
        self.assertEqual(context.today, TODAY)
        self.assertEqual(context.currency_code, "")

    def test_language_is_the_active_one(self, localdate):
        with translation.override("bg"):
            self.assertEqual(self.context().language, "bg")

    def test_language_without_an_active_translation(self, localdate):
        with mock.patch(
            "contuga.contrib.receipts.suggestions.get_language", return_value=None
        ):
            self.assertEqual(self.context().language, settings.LANGUAGE_CODE)

    def test_currency_of_the_default_account(self, localdate):
        self.create_account(name="Eur", currency=self.eur)
        usd = self.create_account(name="Usd", currency=self.usd)
        self.settings.default_account = usd
        self.settings.save()
        self.assertEqual(self.context().currency_code, "USD")

    def test_default_account_without_a_currency_falls_back(self, localdate):
        self.create_account(name="Eur", currency=self.eur)
        no_currency = self.create_account(name="None", currency=self.usd)
        Account.objects.filter(pk=no_currency.pk).update(currency=None)
        no_currency.refresh_from_db()
        self.settings.default_account = no_currency
        self.settings.save()
        self.assertEqual(self.context().currency_code, "EUR")

    def test_currency_of_the_most_used_account(self, localdate):
        category = self.create_category(transaction_type=EXPENDITURE)
        quiet = self.create_account(name="A quiet", currency=self.eur)
        busy = self.create_account(name="B busy", currency=self.usd)
        self.create_transaction(account=busy, category=category)
        self.create_transaction(account=busy, category=category)
        self.create_transaction(account=quiet, category=category)
        self.assertEqual(self.context().currency_code, "USD")

    def test_inactive_accounts_are_skipped(self, localdate):
        self.create_account(name="Old", currency=self.usd, is_active=False)
        inactive_default = self.create_account(
            name="Default", currency=self.usd, is_active=False
        )
        self.settings.default_account = inactive_default
        self.settings.save()
        self.assertEqual(self.context().currency_code, "")
        self.create_account(name="New", currency=self.eur)
        self.assertEqual(self.context().currency_code, "EUR")

    def test_categories_with_descriptions(self, localdate):
        food = self.create_category(
            name="Food", transaction_type=EXPENDITURE, description="Groceries"
        )
        self.create_category(name="Salary", transaction_type=INCOME)
        self.assertEqual(
            self.context().categories, ((str(food.pk), "Food", "Groceries"),)
        )

    def test_tags_are_the_most_used_first_and_limited_to_fifty(self, localdate):
        self.account = self.create_account()
        category = self.create_category(transaction_type=EXPENDITURE)
        rare = self.create_tag(name="rare")
        common = self.create_tag(name="common")
        self.create_tag(name="unused")
        self.create_tag(name="theirs", author=self.create_user(email="o@e.com"))
        self.create_transaction(category=category, tags=[rare, common])
        self.create_transaction(category=category, tags=[common])
        self.assertEqual(self.context().tags, ("common", "rare", "unused"))

        for number in range(60):
            self.create_tag(name=f"tag {number:02}")
        tags = self.context().tags
        self.assertEqual(len(tags), 50)
        self.assertEqual(tags[:2], ("common", "rare"))

    def test_instructions(self, localdate):
        self.settings.receipt_instructions = "Write in English."
        self.settings.save()
        self.assertEqual(self.context().instructions, "Write in English.")

    def test_settings_off_leave_the_lists_empty(self, localdate):
        self.create_category(transaction_type=EXPENDITURE)
        self.create_tag(name="household")
        self.settings.receipt_fill_category = False
        self.settings.save()
        context = self.context()
        self.assertFalse(context.fill_category)
        self.assertEqual(context.categories, ())
        self.assertEqual(context.tags, ("household",))

        self.settings.receipt_fill_category = True
        self.settings.receipt_fill_tags = False
        self.settings.save()
        context = self.context()
        self.assertFalse(context.fill_tags)
        self.assertEqual(context.tags, ())
        self.assertEqual(len(context.categories), 1)
