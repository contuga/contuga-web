import json
from datetime import date

from django.test import TestCase

from contuga.contrib.tags.models import Tag
from contuga.contrib.transactions import constants
from contuga.contrib.transactions.forms import TransactionForm
from contuga.contrib.transactions.models import Transaction
from contuga.mixins import TestMixin


class TransactionFormTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.category = self.create_category()
        self.currency = self.create_currency()
        self.account = self.create_account()

    def get_data(self, **extra):
        data = {
            "type": constants.EXPENDITURE,
            "amount": "10.00",
            "account": self.account.pk,
            "category": self.category.pk,
            "description": "Lunch",
            "date": "2026-12-01",
        }
        data.update(extra)
        return data

    def test_invalid_tags_json_is_rejected(self):
        form = TransactionForm(self.user, data=self.get_data(tags="[not json"))

        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["tags"], ["Invalid tags"])

    def test_tags_without_a_value_are_skipped(self):
        tags = json.dumps([{"value": "Food"}, {"value": ""}, {}])
        form = TransactionForm(self.user, data=self.get_data(tags=tags))

        self.assertTrue(form.is_valid())
        form.instance.author = self.user
        transaction = form.save()

        self.assertListEqual(
            list(transaction.tags.values_list("name", flat=True)), ["Food"]
        )
        self.assertEqual(Tag.objects.count(), 1)

    def test_type_of_a_transfer_leg_is_locked(self):
        expenditure = self.create_expenditure()
        income = Transaction.objects.create(
            type=constants.INCOME,
            amount=10,
            author=self.user,
            account=self.account,
            expenditure_counterpart=expenditure,
        )

        data = self.get_data(type=constants.EXPENDITURE, date=date(2026, 12, 1))
        form = TransactionForm(self.user, data=data, instance=income)

        self.assertTrue(form.fields["type"].disabled)
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["type"], constants.INCOME)

    def test_type_of_a_regular_transaction_can_change(self):
        transaction = self.create_expenditure()

        form = TransactionForm(self.user, data=self.get_data(), instance=transaction)

        self.assertFalse(form.fields["type"].disabled)
