from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from contuga.mixins import TestMixin

from ..models import Budget


class BudgetModelTestCase(TestCase, TestMixin):
    def test_str_and_url(self):
        self.user = self.create_user()
        budget = Budget.objects.create(
            author=self.user,
            category=self.create_category(name="Food"),
            currency=self.create_currency(name="Euro", code="EUR"),
            amount=Decimal("400"),
        )

        self.assertEqual(str(budget), "Food - Euro")
        self.assertEqual(budget.get_absolute_url(), reverse("budgets:list"))
