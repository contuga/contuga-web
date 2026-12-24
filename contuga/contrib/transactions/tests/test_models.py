from decimal import Decimal

from django.test import TestCase

from contuga.contrib.transactions import constants
from contuga.contrib.transactions.models import Transaction
from contuga.mixins import TestMixin


class TransactionModelTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.category = self.create_category()
        self.currency = self.create_currency()
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account()
        self.euro_account = self.create_account(name="Euro account", currency=self.euro)

    def create_transfer(self, amount=100, received=None):
        expenditure = self.create_expenditure(amount=amount)
        income = Transaction.objects.create(
            type=constants.INCOME,
            amount=received or amount,
            author=self.user,
            account=self.euro_account,
            expenditure_counterpart=expenditure,
        )
        return expenditure, income

    def test_str(self):
        transaction = self.create_expenditure(amount=Decimal("12.50"))

        self.assertEqual(str(transaction), "Expenditure - 12.50")

    def test_manager_splits_income_from_expenditures(self):
        income = self.create_income()
        expenditure = self.create_expenditure()

        self.assertListEqual(list(Transaction.objects.income()), [income])
        self.assertListEqual(list(Transaction.objects.expenditures()), [expenditure])

    def test_receipt_kind_is_empty_without_a_receipt(self):
        transaction = self.create_expenditure()

        self.assertEqual(transaction.receipt_kind, "")

    def test_type_of_the_income_leg_cannot_change(self):
        _, income = self.create_transfer()

        income.type = constants.EXPENDITURE

        with self.assertRaises(ValueError):
            income.save()

    def test_type_of_the_expenditure_leg_cannot_change(self):
        expenditure, _ = self.create_transfer()

        expenditure = Transaction.objects.get(pk=expenditure.pk)
        expenditure.type = constants.INCOME

        with self.assertRaises(ValueError):
            expenditure.save()

    def test_exchange_rate_is_none_outside_a_transfer(self):
        self.assertIsNone(self.create_expenditure().exchange_rate)

    def test_exchange_rate_is_the_same_from_both_legs(self):
        expenditure, income = self.create_transfer(amount=100, received=Decimal("51"))

        expenditure = Transaction.objects.get(pk=expenditure.pk)
        income = Transaction.objects.get(pk=income.pk)

        self.assertEqual(income.exchange_rate, Decimal("0.51"))
        self.assertEqual(expenditure.exchange_rate, Decimal("0.51"))
