from datetime import date
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.test import TestCase

from contuga.contrib.budgets.models import Budget
from contuga.mixins import TestMixin

from ..models import BUDGET_NEARLY_SPENT, BUDGET_OVER, PAYMENT_DUE, Notification
from ..reminders import create_reminders

TODAY = date(2026, 12, 10)


class RemindersTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(currency=self.currency)
        self.food = self.create_category(name="Food")
        self.budget = Budget.objects.create(
            author=self.user,
            category=self.food,
            currency=self.currency,
            amount=Decimal("100"),
        )

    def spend(self, amount, day=TODAY, **kwargs):
        return self.create_expenditure(
            amount=Decimal(amount),
            category=kwargs.pop("category", self.food),
            date=day,
            **kwargs,
        )

    def notices(self):
        return list(
            Notification.objects.filter(user=self.user).values_list(
                "kind", "key", "data"
            )
        )

    def test_budget_on_track_gives_nothing(self):
        self.spend("50")

        self.assertEqual(create_reminders(self.user, TODAY), [])

    def test_budget_nearly_spent_then_over(self):
        self.spend("85")

        create_reminders(self.user, TODAY)

        self.assertEqual(
            self.notices(),
            [
                (
                    BUDGET_NEARLY_SPENT,
                    f"{self.budget.pk}:2026-12",
                    {
                        "category": "Food",
                        "currency": "EUR",
                        "spent": "85.00",
                        "amount": "100.00",
                        "ratio": "85.0",
                        "month": "2026-12-01",
                    },
                )
            ],
        )

        self.spend("30")
        create_reminders(self.user, TODAY)

        self.assertEqual(
            sorted(kind for kind, _, _ in self.notices()),
            [BUDGET_NEARLY_SPENT, BUDGET_OVER],
        )

    def test_each_notice_is_created_once(self):
        self.spend("120")

        with self.assertNumQueries(4):
            first = create_reminders(self.user, TODAY)
        second = create_reminders(self.user, TODAY)

        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])
        self.assertEqual(Notification.objects.count(), 1)

    def test_a_new_month_notifies_again(self):
        self.spend("120", day=date(2026, 11, 5))
        create_reminders(self.user, date(2026, 11, 30))
        self.spend("120")

        create_reminders(self.user, TODAY)

        self.assertEqual(
            sorted(key for _, key, _ in self.notices()),
            [f"{self.budget.pk}:2026-11", f"{self.budget.pk}:2026-12"],
        )

    def test_payment_due_within_three_days(self):
        for months in (3, 2, 1):
            self.spend(
                "9.99",
                day=date(2026, 12, 12) - relativedelta(months=months),
                description="Music 12/2026",
                category=None,
            )

        create_reminders(self.user, TODAY)

        self.assertEqual(
            self.notices(),
            [
                (
                    PAYMENT_DUE,
                    "music:EUR:2026-12-12",
                    {
                        "description": "Music 12/2026",
                        "currency": "EUR",
                        "amount": "9.99",
                        "due": "2026-12-12",
                    },
                )
            ],
        )

    def test_payments_further_ahead_or_overdue_give_nothing(self):
        for months in (3, 2, 1):
            # Due on the 20th: too far ahead.
            self.spend(
                "50",
                day=date(2026, 12, 20) - relativedelta(months=months),
                description="Gym",
                category=None,
            )
            # Was due on the 8th: already past.
            self.spend(
                "15",
                day=date(2026, 12, 8) - relativedelta(months=months),
                description="Cloud",
                category=None,
            )

        self.assertEqual(create_reminders(self.user, TODAY), [])

    def test_only_the_users_own(self):
        other_user = self.create_user(email="richard.roe@example.com")
        other_account = self.create_account(owner=other_user, currency=self.currency)
        other_food = self.create_category(name="Food", author=other_user)
        Budget.objects.create(
            author=other_user, category=other_food, currency=self.currency, amount=10
        )
        self.spend("500", account=other_account, author=other_user, category=other_food)

        self.assertEqual(create_reminders(self.user, TODAY), [])
        self.assertEqual(len(create_reminders(other_user, TODAY)), 1)
