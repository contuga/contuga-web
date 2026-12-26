from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import TestCase

from contuga.mixins import TestMixin

from ..models import Goal


@mock.patch(
    "contuga.contrib.goals.models.timezone.localdate", return_value=date(2026, 11, 20)
)
class GoalTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()

    def goal(self, balance, target_date=None, amount="1000"):
        account = self.create_account()
        account.balance = Decimal(balance)
        return Goal(
            author=self.user, account=account, amount=Decimal(amount), date=target_date
        )

    def test_progress(self, localdate):
        goal = self.goal("250")

        self.assertEqual(goal.saved, 250)
        self.assertEqual(goal.remaining, 750)
        self.assertEqual(goal.ratio, 25)
        self.assertEqual(goal.status, "saving")
        self.assertIsNone(goal.monthly)

    def test_an_overdrawn_account_has_nothing_saved(self, localdate):
        goal = self.goal("-50")

        self.assertEqual(goal.saved, 0)
        self.assertEqual(goal.remaining, 1000)

    def test_reached(self, localdate):
        # Also when its date has passed.
        goal = self.goal("1200", target_date=date(2026, 1, 1))

        self.assertEqual(goal.status, "reached")
        self.assertEqual(goal.remaining, 0)
        self.assertIsNone(goal.monthly)

    def test_overdue(self, localdate):
        goal = self.goal("10", target_date=date(2026, 11, 19))

        self.assertEqual(goal.status, "overdue")
        self.assertIsNone(goal.monthly)

    def test_monthly_amount(self, localdate):
        for target_date, expected in (
            (date(2026, 11, 20), "1000.00"),
            (date(2026, 12, 1), "1000.00"),
            # Rounded up, so that it's enough.
            (date(2027, 2, 1), "333.34"),
            (date(2027, 11, 1), "83.34"),
        ):
            with self.subTest(target_date):
                goal = self.goal("0", target_date=target_date)
                self.assertEqual(goal.monthly, Decimal(expected))

    def test_ordering_puts_goals_without_a_date_last(self, localdate):
        for target_date in (None, date(2028, 1, 1), date(2027, 1, 1)):
            goal = self.goal("0", target_date=target_date)
            goal.account.save()
            goal.save()

        self.assertEqual(
            list(Goal.objects.values_list("date", flat=True)),
            [date(2027, 1, 1), date(2028, 1, 1), None],
        )
