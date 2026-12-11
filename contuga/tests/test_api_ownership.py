from decimal import Decimal

from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from contuga.contrib.accounts.models import Account
from contuga.contrib.budgets.models import Budget
from contuga.contrib.categories.models import CategoryRule
from contuga.contrib.currencies.models import ExchangeRate
from contuga.contrib.transactions.models import Transaction
from contuga.mixins import TestMixin


class APIOwnershipTestCase(APITestCase, TestMixin):
    """No API endpoint lets a user point their data at another user's."""

    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com")
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Mine", currency=self.currency)
        self.category = self.create_category(name="Food")
        self.transaction = self.create_expenditure(amount=Decimal("10"))

        self.other_user = self.create_user(email="richard.roe@example.com")
        self.theirs = {
            "currency": self.create_currency(name="Lev", author=self.other_user),
            "category": self.create_category(name="Theirs", author=self.other_user),
            "tag": self.create_tag(name="Theirs", author=self.other_user),
        }
        self.theirs["account"] = self.create_account(
            name="Theirs", owner=self.other_user, currency=self.theirs["currency"]
        )
        self.theirs["transaction"] = self.create_expenditure(
            amount=Decimal("5"),
            account=self.theirs["account"],
            author=self.other_user,
            category=self.theirs["category"],
        )

        token, _ = Token.objects.get_or_create(user=self.user)
        self.client = APIClient(HTTP_AUTHORIZATION="Token " + token.key)

    def url(self, name, obj):
        return "http://testserver" + reverse(f"{name}-detail", args=[obj.pk])

    def mine(self, name, obj):
        return self.url(name, obj)

    def their(self, key):
        name = {"tag": "tag"}.get(key, key)
        return self.url(name, self.theirs[key])

    def assert_rejected(self, response, field):
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn(field, response.json())

    def test_transactions(self):
        valid = {
            "type": "expenditure",
            "amount": "1000.00",
            "account": self.mine("account", self.account),
            "category": self.mine("category", self.category),
            "date": "2026-12-10",
        }
        cases = {
            "account": {"account": self.their("account")},
            "category": {"category": self.their("category")},
            "tags": {"tags": [self.their("tag")]},
            "expenditure_counterpart": {
                "type": "income",
                "category": None,
                "expenditure_counterpart": self.their("transaction"),
            },
        }

        for field, changes in cases.items():
            with self.subTest(field):
                response = self.client.post(
                    reverse("transaction-list"), {**valid, **changes}, format="json"
                )

                self.assert_rejected(response, field)

        response = self.client.patch(
            self.url("transaction", self.transaction),
            {"account": self.their("account")},
            format="json",
        )
        self.assert_rejected(response, "account")

        self.assertEqual(
            Transaction.objects.filter(account=self.theirs["account"]).count(), 1
        )

    def test_accounts(self):
        response = self.client.post(
            reverse("account-list"),
            {"name": "New", "currency": self.their("currency")},
            format="json",
        )

        self.assert_rejected(response, "currency")
        self.assertFalse(Account.objects.filter(name="New").exists())

    def test_settings(self):
        url = self.url("settings", self.user.settings)
        cases = {
            "default_account": self.their("account"),
            "default_incomes_category": self.their("category"),
            "default_expenditures_category": self.their("category"),
            "base_currency": self.their("currency"),
        }

        for field, value in cases.items():
            with self.subTest(field):
                response = self.client.patch(url, {field: value}, format="json")

                self.assert_rejected(response, field)

        self.user.settings.refresh_from_db()
        self.assertIsNone(self.user.settings.default_account)

    def test_budgets(self):
        valid = {
            "category": self.mine("category", self.category),
            "currency": self.mine("currency", self.currency),
            "amount": "100.00",
        }

        for field in ("category", "currency"):
            with self.subTest(field):
                response = self.client.post(
                    reverse("budget-list"),
                    {**valid, field: self.their(field)},
                    format="json",
                )

                self.assert_rejected(response, field)

        self.assertFalse(Budget.objects.exists())

    def test_category_rules(self):
        valid = {
            "pattern": "lidl",
            "transaction_type": "all",
            "category": self.mine("category", self.category),
        }
        cases = {
            "category": self.their("category"),
            "account": self.their("account"),
            "tags": [self.their("tag")],
        }

        for field, value in cases.items():
            with self.subTest(field):
                response = self.client.post(
                    reverse("category-rule-list"),
                    {**valid, field: value},
                    format="json",
                )

                self.assert_rejected(response, field)

        self.assertFalse(CategoryRule.objects.exists())

    def test_exchange_rates(self):
        valid = {
            "from_currency": self.mine("currency", self.currency),
            "to_currency": self.mine(
                "currency", self.create_currency(name="Dollar", code="USD")
            ),
            "rate": "1.5",
            "date": "2026-12-10",
        }

        for field in ("from_currency", "to_currency"):
            with self.subTest(field):
                response = self.client.post(
                    reverse("exchange-rate-list"),
                    {**valid, field: self.their("currency")},
                    format="json",
                )

                self.assert_rejected(response, field)

        self.assertFalse(ExchangeRate.objects.exists())

    def test_own_objects_still_work(self):
        response = self.client.post(
            reverse("transaction-list"),
            {
                "type": "expenditure",
                "amount": "12.00",
                "account": self.mine("account", self.account),
                "category": self.mine("category", self.category),
                "tags": [self.mine("tag", self.create_tag(name="Mine"))],
                "date": "2026-12-10",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.content)
