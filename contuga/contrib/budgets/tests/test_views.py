from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone, translation

from contuga.mixins import TestMixin

from .. import utils
from ..models import Budget


class BudgetViewsTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(currency=self.currency)
        self.category = self.create_category(name="Food")
        self.client.force_login(self.user)

    def create_budget(self, amount="400", **kwargs):
        return Budget.objects.create(
            author=kwargs.pop("author", self.user),
            category=kwargs.pop("category", self.category),
            currency=kwargs.pop("currency", self.currency),
            amount=Decimal(amount),
        )

    def test_list_requires_login(self):
        self.client.logout()

        response = self.client.get(reverse("budgets:list"))

        self.assertEqual(response.status_code, 302)

    def test_list_shows_this_months_spending(self):
        budget = self.create_budget()
        self.create_expenditure(amount=Decimal("350"), category=self.category)

        response = self.client.get(reverse("budgets:list"))

        self.assertEqual(response.status_code, 200)
        today = timezone.localdate()
        self.assertEqual(response.context["month"], today.replace(day=1))
        expected = utils.get_budget_status(self.user, today.replace(day=1), today)
        history = utils.get_budget_history(self.user, today=today)
        for status in expected:
            status["history"] = history[status["pk"]]
        self.assertEqual(response.context["budgets"], expected)
        self.assertContains(response, "350.00 of 400.00 EUR")
        self.assertContains(response, "50.00 EUR left")
        self.assertContains(response, 'data-status="nearly_spent"')
        self.assertContains(response, reverse("budgets:update", args=[budget.pk]))

    def test_list_shows_the_last_months(self):
        self.create_budget(amount="100")
        last_month = timezone.localdate().replace(day=1) - relativedelta(months=1)
        self.create_expenditure(
            amount=Decimal("130"), category=self.category, date=last_month
        )

        response = self.client.get(reverse("budgets:list"))

        self.assertContains(response, 'class="budget-month', count=6)
        self.assertContains(response, 'data-status="over"', count=1)
        self.assertContains(response, "Kept 4 of the last 5 months")
        self.assertContains(
            response, f'{last_month.strftime("%B %Y")}: 130.00 of 100.00 EUR (130.0%)'
        )

    def test_list_shows_overspending(self):
        self.create_budget(amount="100")
        self.create_expenditure(amount=Decimal("130"), category=self.category)

        response = self.client.get(reverse("budgets:list"))

        self.assertContains(response, "Over by 30.00 EUR")
        self.assertContains(response, 'style="width: 100%"')

    def test_list_in_bulgarian(self):
        self.create_budget(amount="100")
        self.create_expenditure(amount=Decimal("130"), category=self.category)

        # override() restores the language that LocaleMiddleware switches to.
        with translation.override("bg"):
            response = self.client.get(reverse("budgets:list"))

        self.assertContains(response, "Бюджети")
        self.assertContains(response, "130.00 от 100.00 EUR")
        self.assertContains(response, "Надвишен с 30.00 EUR")

    def test_list_without_budgets(self):
        response = self.client.get(reverse("budgets:list"))

        self.assertContains(response, "No budgets yet.")

    def test_create(self):
        response = self.client.post(
            reverse("budgets:create"),
            {
                "category": self.category.pk,
                "currency": self.currency.pk,
                "amount": "250.00",
            },
        )

        self.assertRedirects(response, reverse("budgets:list"))
        budget = Budget.objects.get()
        self.assertEqual(
            (budget.author, budget.category, budget.currency, budget.amount),
            (self.user, self.category, self.currency, Decimal("250")),
        )

    def test_create_form_only_offers_own_expenditure_categories_and_currencies(self):
        other_user = self.create_user(
            email="richard.roe@example.com", password="password"
        )
        theirs = self.create_category(name="Theirs", author=other_user)
        salary = self.create_category(name="Salary", transaction_type="income")
        lev = self.create_currency(name="Lev", code="BGN", author=other_user)

        form = self.client.get(reverse("budgets:create")).context["form"]

        categories = list(form.fields["category"].queryset)
        self.assertIn(self.category, categories)
        self.assertNotIn(theirs, categories)
        self.assertNotIn(salary, categories)
        self.assertEqual(list(form.fields["currency"].queryset), [self.currency])
        self.assertNotIn(lev, form.fields["currency"].queryset)

    def test_create_rejects_a_second_budget_for_the_same_category_and_currency(self):
        self.create_budget()

        response = self.client.post(
            reverse("budgets:create"),
            {
                "category": self.category.pk,
                "currency": self.currency.pk,
                "amount": "250.00",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertEqual(Budget.objects.count(), 1)

    def test_update(self):
        budget = self.create_budget()

        response = self.client.post(
            reverse("budgets:update", args=[budget.pk]),
            {
                "category": self.category.pk,
                "currency": self.currency.pk,
                "amount": "500.00",
            },
        )

        self.assertRedirects(response, reverse("budgets:list"))
        budget.refresh_from_db()
        self.assertEqual(budget.amount, Decimal("500"))

    def test_delete(self):
        budget = self.create_budget()

        response = self.client.post(reverse("budgets:delete", args=[budget.pk]))

        self.assertRedirects(response, reverse("budgets:list"))
        self.assertFalse(Budget.objects.exists())

    def test_cannot_change_other_users_budgets(self):
        other_user = self.create_user(
            email="richard.roe@example.com", password="password"
        )
        budget = self.create_budget(
            author=other_user,
            category=self.create_category(name="Theirs", author=other_user),
            currency=self.create_currency(author=other_user),
        )

        for name in ("budgets:update", "budgets:delete"):
            with self.subTest(name):
                response = self.client.get(reverse(name, args=[budget.pk]))
                self.assertEqual(response.status_code, 404)
