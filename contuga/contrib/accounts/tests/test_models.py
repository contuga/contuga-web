from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from contuga.mixins import TestMixin

from ..models import Account


class AccountModelTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.category = self.create_category()
        self.account = self.create_account()

    def test_str_and_url(self):
        self.assertEqual(str(self.account), "Account name")
        self.assertEqual(
            self.account.get_absolute_url(),
            reverse("accounts:detail", kwargs={"pk": self.account.pk}),
        )

    def test_manager_splits_active_from_deactivated(self):
        deactivated = self.create_account(name="Old", is_active=False)

        self.assertListEqual(list(Account.objects.active()), [self.account])
        self.assertListEqual(list(Account.objects.deactivated()), [deactivated])
        self.assertListEqual(
            list(Account.objects.active(name="Old")),
            [],
        )

    def test_balance_signs(self):
        self.create_income(amount=Decimal("30"))
        self.account.refresh_from_db()
        self.assertTrue(self.account.is_balance_positive)
        self.assertFalse(self.account.is_balance_negative)

        self.create_expenditure(amount=Decimal("50"))
        self.account.refresh_from_db()
        self.assertFalse(self.account.is_balance_positive)
        self.assertTrue(self.account.is_balance_negative)

    def test_calculate_balance(self):
        self.create_income(amount=Decimal("100"), date=date(2026, 12, 1))
        self.create_expenditure(amount=Decimal("30"), date=date(2026, 12, 10))

        self.assertEqual(self.account.calculate_balance(), Decimal("70"))

    def test_calculate_balance_up_to_a_date(self):
        self.create_income(amount=Decimal("100"), date=date(2026, 12, 1))
        self.create_expenditure(amount=Decimal("30"), date=date(2026, 12, 10))

        self.assertEqual(
            self.account.calculate_balance(date=date(2026, 12, 5)), Decimal("100")
        )
        self.assertEqual(
            self.account.calculate_balance(date=date(2026, 11, 30)), Decimal("0")
        )
