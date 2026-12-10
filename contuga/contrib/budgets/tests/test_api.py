from decimal import Decimal

from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from contuga.contrib.transactions.constants import INCOME
from contuga.mixins import TestMixin

from ..models import Budget


class BudgetAPITestCase(APITestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.category = self.create_category(name="Food")

        token, _ = Token.objects.get_or_create(user=self.user)
        self.client = APIClient(HTTP_AUTHORIZATION="Token " + token.key)

    def url(self, name, *args):
        return "http://testserver" + reverse(name, args=args)

    def payload(self, category=None, currency=None, amount="400.00"):
        return {
            "category": self.url("category-detail", (category or self.category).pk),
            "currency": self.url("currency-detail", (currency or self.currency).pk),
            "amount": amount,
        }

    def test_requires_authentication(self):
        response = APIClient().get(reverse("budget-list"))

        self.assertEqual(response.status_code, 403)

    def test_create_and_list(self):
        response = self.client.post(reverse("budget-list"), self.payload())

        self.assertEqual(response.status_code, 201, response.json())
        budget = Budget.objects.get()
        self.assertEqual(budget.author, self.user)
        self.assertEqual(budget.amount, Decimal("400"))

        response = self.client.get(reverse("budget-list"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)
        result = response.json()["results"][0]
        self.assertEqual(result["amount"], "400.00")
        self.assertEqual(result["category"], self.payload()["category"])
        self.assertEqual(result["url"], self.url("budget-detail", budget.pk))

    def test_update_and_delete(self):
        budget = Budget.objects.create(
            author=self.user,
            category=self.category,
            currency=self.currency,
            amount=Decimal("400"),
        )
        url = reverse("budget-detail", args=[budget.pk])

        response = self.client.patch(url, {"amount": "250.00"})

        self.assertEqual(response.status_code, 200, response.json())
        budget.refresh_from_db()
        self.assertEqual(budget.amount, Decimal("250"))

        response = self.client.delete(url)

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Budget.objects.exists())

    def test_one_budget_per_category_and_currency(self):
        self.client.post(reverse("budget-list"), self.payload())

        response = self.client.post(reverse("budget-list"), self.payload())

        self.assertEqual(response.status_code, 400)
        self.assertIn("non_field_errors", response.json())

    def test_rejects_invalid_values(self):
        other_user = self.create_user(
            email="richard.roe@example.com", password="password"
        )
        cases = {
            "category": self.payload(
                category=self.create_category(name="Theirs", author=other_user)
            ),
            "currency": self.payload(currency=self.create_currency(author=other_user)),
            "amount": self.payload(amount="0"),
        }
        income_category = self.create_category(name="Salary", transaction_type=INCOME)
        cases["income category"] = self.payload(category=income_category)

        for case, payload in cases.items():
            with self.subTest(case):
                response = self.client.post(reverse("budget-list"), payload)

                self.assertEqual(response.status_code, 400)
                field = case.split()[-1]
                self.assertEqual(list(response.json()), [field])

    def test_other_users_budgets_are_hidden(self):
        other_user = self.create_user(
            email="richard.roe@example.com", password="password"
        )
        budget = Budget.objects.create(
            author=other_user,
            category=self.create_category(name="Theirs", author=other_user),
            currency=self.create_currency(author=other_user),
            amount=Decimal("10"),
        )

        self.assertEqual(self.client.get(reverse("budget-list")).json()["count"], 0)
        response = self.client.get(reverse("budget-detail", args=[budget.pk]))
        self.assertEqual(response.status_code, 404)

    def test_schema_documents_budgets(self):
        response = self.client.get(reverse("schema"), {"format": "json"})

        operation = response.json()["paths"][reverse("budget-list")]["post"]
        self.assertIn("requestBody", operation)

    def test_history(self):
        budget = Budget.objects.create(
            author=self.user,
            category=self.category,
            currency=self.currency,
            amount=Decimal("100"),
        )
        account = self.create_account(currency=self.currency)
        self.create_expenditure(
            amount=Decimal("120"), category=self.category, account=account
        )

        response = self.client.get(reverse("budget-history", args=[budget.pk]))

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data["months"]), 6)
        self.assertEqual(
            data["months"][-1],
            {
                "month": timezone.localdate().replace(day=1).isoformat(),
                "spent": "120.00",
                "ratio": "120.0",
                "status": "over",
            },
        )
        self.assertEqual((data["kept"], data["finished"]), (5, 5))

    def test_history_of_another_users_budget(self):
        other_user = self.create_user(
            email="richard.roe@example.com", password="password"
        )
        budget = Budget.objects.create(
            author=other_user,
            category=self.create_category(name="Theirs", author=other_user),
            currency=self.create_currency(author=other_user),
            amount=Decimal("10"),
        )

        response = self.client.get(reverse("budget-history", args=[budget.pk]))

        self.assertEqual(response.status_code, 404)
