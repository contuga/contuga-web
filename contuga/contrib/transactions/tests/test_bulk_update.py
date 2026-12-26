import json
from datetime import timedelta
from uuid import uuid4

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from contuga.contrib.categories.constants import EXPENDITURE
from contuga.contrib.transactions.models import Transaction
from contuga.mixins import TestMixin


class BulkUpdateTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.food = self.create_category(name="Food", transaction_type=EXPENDITURE)
        self.lunch = self.create_expenditure(description="Lunch")
        self.dinner = self.create_expenditure(description="Dinner")
        self.salary = self.create_income(description="Salary")
        self.client.force_login(self.user)

    def change(self, *transactions, tags=(), **data):
        return self.client.post(
            reverse("transactions:bulk_update"),
            {
                "transactions": [getattr(item, "pk", item) for item in transactions],
                "tags": json.dumps([{"value": tag} for tag in tags]) if tags else "",
                **data,
            },
            follow=True,
        )

    def messages(self, response):
        return [str(message) for message in response.context["messages"]]

    def test_category_and_tags_are_set(self):
        old = timezone.now() - timedelta(days=3)
        Transaction.objects.update(updated_at=old)
        self.lunch.tags.add(self.create_tag("work"))

        response = self.change(
            self.lunch, self.dinner, category=self.food.pk, tags=["out", "work"]
        )

        self.assertEqual(self.messages(response), ["2 transactions changed."])
        for transaction in (self.lunch, self.dinner):
            transaction.refresh_from_db()
            self.assertEqual(transaction.category, self.food)
            self.assertGreater(transaction.updated_at, old)
            self.assertCountEqual(
                transaction.tags.values_list("name", flat=True), ["out", "work"]
            )
        self.salary.refresh_from_db()
        self.assertIsNone(self.salary.category)
        self.assertEqual(self.salary.updated_at, old)

    def test_tags_alone_keep_the_category(self):
        self.lunch.category = self.food
        self.lunch.save()

        self.change(self.lunch, tags=["out"])

        self.lunch.refresh_from_db()
        self.assertEqual(self.lunch.category, self.food)

    def test_a_category_for_another_type_is_not_set(self):
        response = self.change(self.lunch, self.salary, category=self.food.pk)

        self.salary.refresh_from_db()
        self.assertIsNone(self.salary.category)
        self.assertEqual(
            self.messages(response),
            [
                "1 transaction changed.",
                "The category isn't for the type of 1 transaction, "
                "which kept its own.",
            ],
        )

    def test_nothing_chosen(self):
        cases = {
            "Choose transactions first.": self.change(category=self.food.pk),
            "Choose a category or tags to set.": self.change(self.lunch),
        }
        for message, response in cases.items():
            with self.subTest(message):
                self.assertEqual(self.messages(response), [message])

    def test_invalid_input_is_reported(self):
        for transactions, data in (
            (["not-a-uuid"], {}),
            ([uuid4()], {}),
            ([self.lunch], {"tags": "[5]"}),
        ):
            with self.subTest(transactions):
                data = {"category": self.food.pk, **data}
                response = self.client.post(
                    reverse("transactions:bulk_update"),
                    {
                        "transactions": [getattr(t, "pk", t) for t in transactions],
                        **data,
                    },
                    follow=True,
                )
                self.assertEqual(len(self.messages(response)), 1)
        self.lunch.refresh_from_db()
        self.assertIsNone(self.lunch.category)

    def test_other_users_data_is_out_of_reach(self):
        other = self.create_user("richard.roe@example.com", "password")
        theirs = self.create_expenditure(
            author=other, account=self.create_account(owner=other)
        )
        their_category = self.create_category(name="Theirs", author=other)

        self.change(self.lunch, theirs, category=self.food.pk, tags=["mine"])
        self.change(self.lunch, category=their_category.pk)

        for transaction in (theirs, self.lunch):
            transaction.refresh_from_db()
            self.assertIsNone(transaction.category)
            self.assertFalse(transaction.tags.exists())

    def test_the_filters_are_kept_and_only_the_list_is_returned_to(self):
        url = reverse("transactions:list")
        for query, expected in (
            ("type=expenditure&page=2", f"{url}?type=expenditure&page=2"),
            ("", url),
            ("//evil.example/", f"{url}?%2F%2Fevil.example%2F="),
        ):
            with self.subTest(query):
                response = self.client.post(
                    reverse("transactions:bulk_update"), {"query": query}
                )
                self.assertRedirects(response, expected, fetch_redirect_response=False)

    def test_requires_login_and_post(self):
        url = reverse("transactions:bulk_update")
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.logout()
        self.assertEqual(self.client.post(url).status_code, 302)
