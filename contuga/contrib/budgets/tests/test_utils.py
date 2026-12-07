from datetime import date
from decimal import Decimal

from django.test import TestCase

from contuga.contrib.analytics.tests.utils import create_transfer
from contuga.mixins import TestMixin

from .. import utils
from ..models import Budget


class BudgetStatusTestCase(TestCase, TestMixin):
    start_date = date(2025, 11, 1)
    end_date = date(2025, 11, 20)

    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(currency=self.currency)
        self.food = self.create_category(name="Food")
        self.budget = Budget.objects.create(
            author=self.user,
            category=self.food,
            currency=self.currency,
            amount=Decimal("400"),
        )

    def status(self):
        return utils.get_budget_status(self.user, self.start_date, self.end_date)

    def test_spending_in_the_category_and_period(self):
        self.create_expenditure(
            amount=Decimal("100"), category=self.food, date=date(2025, 11, 1)
        )
        self.create_expenditure(
            amount=Decimal("50.50"), category=self.food, date=date(2025, 11, 20)
        )

        with self.assertNumQueries(1):
            status = self.status()

        self.assertEqual(
            status,
            [
                {
                    "pk": self.budget.pk,
                    "category": {"pk": self.food.pk, "name": "Food"},
                    "currency": {
                        "pk": self.currency.pk,
                        "code": "EUR",
                        "name": "Euro",
                    },
                    "amount": Decimal("400"),
                    "spent": Decimal("150.50"),
                    "remaining": Decimal("249.50"),
                    "overspent": Decimal("0"),
                    "ratio": Decimal("37.6"),
                    "status": utils.ON_TRACK,
                }
            ],
        )

    def test_unrelated_spending_is_left_out(self):
        other_category = self.create_category(name="Rent")
        dollar = self.create_currency(name="US Dollar", code="USD")
        dollar_account = self.create_account(name="Dollars", currency=dollar)
        inactive = self.create_account(
            name="Old", currency=self.currency, is_active=False
        )
        savings = self.create_account(name="Savings", currency=self.currency)

        self.create_expenditure(
            amount=Decimal("1"), category=other_category, date=date(2025, 11, 5)
        )
        self.create_expenditure(
            amount=Decimal("2"),
            category=self.food,
            account=dollar_account,
            date=date(2025, 11, 5),
        )
        self.create_expenditure(
            amount=Decimal("4"),
            category=self.food,
            account=inactive,
            date=date(2025, 11, 5),
        )
        self.create_expenditure(
            amount=Decimal("8"), category=self.food, date=date(2025, 10, 31)
        )
        self.create_expenditure(
            amount=Decimal("16"), category=self.food, date=date(2025, 11, 21)
        )
        self.create_income(
            amount=Decimal("32"), category=self.food, date=date(2025, 11, 5)
        )
        income = create_transfer(
            self.account, savings, Decimal("64"), date(2025, 11, 5)
        )
        income.expenditure_counterpart.category = self.food
        income.expenditure_counterpart.save()

        self.assertEqual(self.status()[0]["spent"], Decimal("0"))

    def test_status_by_share_spent(self):
        cases = [
            (Decimal("319.99"), utils.ON_TRACK),
            (Decimal("320"), utils.NEARLY_SPENT),
            (Decimal("400"), utils.NEARLY_SPENT),
            (Decimal("400.01"), utils.OVER),
        ]

        for spent, expected in cases:
            with self.subTest(spent=spent):
                row = {
                    "pk": self.budget.pk,
                    "amount": Decimal("400"),
                    "spent": spent,
                    "category__pk": self.food.pk,
                    "category__name": "Food",
                    "currency__pk": self.currency.pk,
                    "currency__code": "EUR",
                    "currency__name": "Euro",
                }
                status = utils.budget_status(row)
                self.assertEqual(status["status"], expected)
                self.assertEqual(
                    status["overspent"], max(spent - Decimal("400"), Decimal("0"))
                )

    def test_other_users_budgets_are_left_out(self):
        other_user = self.create_user(
            email="richard.roe@example.com", password="password"
        )
        Budget.objects.create(
            author=other_user,
            category=self.create_category(name="Theirs", author=other_user),
            currency=self.create_currency(name="Lev", code="BGN", author=other_user),
            amount=Decimal("10"),
        )

        self.assertEqual([budget["pk"] for budget in self.status()], [self.budget.pk])
