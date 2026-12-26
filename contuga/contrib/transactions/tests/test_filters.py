import json
from datetime import timedelta

from django.test import RequestFactory, TestCase
from django.urls import reverse

from contuga.contrib.transactions.filters import TransactionFilterSet
from contuga.contrib.transactions.models import Transaction
from contuga.mixins import TestMixin


class TransactionFilterTests(TestCase, TestMixin):
    def setUp(self):
        self.data_john = self.create_test_data(name="John")
        self.data_richard = self.create_test_data(name="Richard")
        request_factory = RequestFactory()
        url = reverse("transactions:list")
        self.request = request_factory.get(url)
        self.request.user = self.data_john["user"]

    def create_test_data(self, name):
        user = self.create_user(f"{name}@example.com", "password")
        category = self.create_category(author=user, name=f"{name}'s category")
        self.currency = self.create_currency(name=f"{name}'s currency", author=user)

        account = self.create_account(owner=user, name=f"{name}'s account")
        transaction = self.create_transaction(
            author=user, category=category, account=account
        )

        return {
            "user": user,
            "category": category,
            "account": account,
            "transaction": transaction,
        }

    def test_only_categories_of_current_user_are_shown(self):
        filter = TransactionFilterSet(request=self.request)

        self.assertQuerySetEqual(
            filter.form.fields["category"].queryset,
            self.data_john["user"].categories.all(),
            transform=lambda x: x,
        )

    def test_only_accounts_of_current_user_are_shown(self):
        filter = TransactionFilterSet(request=self.request)

        self.assertQuerySetEqual(
            filter.form.fields["account"].queryset,
            self.data_john["user"].accounts.all(),
            transform=lambda x: x,
        )

    def test_tags_filter_with_a_single_tag(self):
        user = self.data_john["user"]
        account = self.data_john["account"]

        first_tag = self.create_tag(name="First tag", author=user)
        second_tag = self.create_tag(name="Second tag", author=user)

        second_transaction = self.create_income(
            author=user, account=account, tags=[first_tag]
        )
        third_transaction = self.create_income(
            author=user, account=account, tags=[first_tag]
        )

        self.create_income(author=user, account=account, tags=[second_tag])

        tags = [{"value": first_tag.name}]
        data = {"tags": json.dumps(tags)}
        filter = TransactionFilterSet(data=data, request=self.request)

        self.assertListEqual(list(filter.qs), [third_transaction, second_transaction])

    def test_tags_filter_with_multiple_tags(self):
        user = self.data_john["user"]
        account = self.data_john["account"]

        first_tag = self.create_tag(name="First tag", author=user)
        second_tag = self.create_tag(name="Second tag", author=user)
        third_tag = self.create_tag(name="Third tag", author=user)

        second_transaction = self.create_income(
            author=user, account=account, tags=[first_tag]
        )
        third_transaction = self.create_income(
            author=user, account=account, tags=[second_tag]
        )

        self.create_income(author=user, account=account, tags=[third_tag])

        tags = [{"value": first_tag.name}, {"value": second_tag.name}]
        data = {"tags": json.dumps(tags)}
        filter = TransactionFilterSet(data=data, request=self.request)

        self.assertListEqual(list(filter.qs), [third_transaction, second_transaction])

    def test_created_at_filter(self):
        transaction = self.data_john["transaction"]
        second_transaction = self.create_income(
            author=self.data_john["user"],
            category=self.data_john["category"],
            account=self.data_john["account"],
            description="Second transaction description",
        )

        date_string = transaction.created_at.strftime("%m/%d/%Y")
        data = {"created_at": f"{date_string} - {date_string}"}
        filter = TransactionFilterSet(data=data, request=self.request)

        self.assertListEqual(list(filter.qs), [second_transaction, transaction])

        yesterday = transaction.created_at - timedelta(days=1)
        date_string = yesterday.strftime("%m/%d/%Y")
        data = {"created_at": f"{date_string} - {date_string}"}
        filter = TransactionFilterSet(data=data, request=self.request)
        self.assertListEqual(list(filter.qs), [])

    def test_date_filter(self):
        transaction = self.data_john["transaction"]
        past_date = transaction.date - timedelta(days=10)
        past_transaction = self.create_income(
            author=self.data_john["user"],
            category=self.data_john["category"],
            account=self.data_john["account"],
            description="Past transaction description",
            date=past_date,
        )

        date_string = past_date.strftime("%m/%d/%Y")
        data = {"date": f"{date_string} - {date_string}"}
        filter = TransactionFilterSet(data=data, request=self.request)
        self.assertListEqual(list(filter.qs), [past_transaction])

        start = (past_date - timedelta(days=1)).strftime("%m/%d/%Y")
        end = transaction.date.strftime("%m/%d/%Y")
        data = {"date": f"{start} - {end}"}
        filter = TransactionFilterSet(data=data, request=self.request)
        self.assertListEqual(list(filter.qs), [transaction, past_transaction])

    def test_ordering_by_date(self):
        transaction = self.data_john["transaction"]
        older = self.create_income(
            author=self.data_john["user"],
            category=self.data_john["category"],
            account=self.data_john["account"],
            date=transaction.date - timedelta(days=5),
        )

        filter = TransactionFilterSet(data={"ordering": "date"}, request=self.request)
        self.assertEqual(filter.qs.first(), older)
        self.assertEqual(filter.qs.last().date, transaction.date)

        filter = TransactionFilterSet(data={"ordering": "-date"}, request=self.request)
        self.assertEqual(filter.qs.last(), older)

    def test_updated_at_filter(self):
        transaction = self.data_john["transaction"]
        second_transaction = self.create_income(
            author=self.data_john["user"],
            category=self.data_john["category"],
            account=self.data_john["account"],
            description="Second transaction description",
        )
        date_string = transaction.updated_at.strftime("%m/%d/%Y")
        data = {"updated_at": f"{date_string} - {date_string}"}
        filter = TransactionFilterSet(data=data, request=self.request)
        self.assertListEqual(list(filter.qs), [second_transaction, transaction])

        yesterday = transaction.updated_at - timedelta(days=1)
        date_string = yesterday.strftime("%m/%d/%Y")
        data = {"updated_at": f"{date_string} - {date_string}"}
        filter = TransactionFilterSet(data=data, request=self.request)
        self.assertListEqual(list(filter.qs), [])

    def test_no_categories_or_accounts_are_shown_without_a_request(self):
        filter = TransactionFilterSet()

        self.assertFalse(filter.form.fields["category"].queryset.exists())
        self.assertFalse(filter.form.fields["account"].queryset.exists())

    def test_invalid_tags_are_reported_and_not_applied(self):
        for tags in (
            "[not json",
            "5",
            '["food"]',
            '[{"name": "food"}]',
            '[{"value": 5}]',
        ):
            with self.subTest(tags=tags):
                filter = TransactionFilterSet(data={"tags": tags}, request=self.request)

                self.assertEqual(filter.form.errors["tags"], ["Invalid tags"])
                self.assertCountEqual(filter.qs, Transaction.objects.all())

    def test_malformed_date_ranges_are_reported_and_not_applied(self):
        for field in ("date", "created_at", "updated_at"):
            for value in ("garbage", "not - dates", "01/01/2026 - 02/01/2026 - x"):
                with self.subTest(field=field, value=value):
                    filter = TransactionFilterSet(
                        data={field: value}, request=self.request
                    )

                    self.assertEqual(filter.form.errors[field], ["Invalid date range"])
                    self.assertCountEqual(filter.qs, Transaction.objects.all())
