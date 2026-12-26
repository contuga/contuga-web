import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from contuga.contrib.analytics.tests.utils import create_transfer
from contuga.contrib.categories.constants import INCOME
from contuga.mixins import TestMixin


class RepeatTransactionTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.client.force_login(self.user)

    def form(self, pk, status=200):
        response = self.client.get(reverse("transactions:create"), {"repeat": pk})
        self.assertEqual(response.status_code, status)
        return response.context["form"] if status == 200 else None

    def test_the_form_is_filled_in_for_today(self):
        work = self.create_category(name="Work", transaction_type=INCOME)
        salary = self.create_income(
            amount=Decimal("3200.50"),
            category=work,
            tags=[self.create_tag("a, b")],
            description="Salary",
            date=date(2025, 1, 2),
        )

        form = self.form(salary.pk)

        values = {name: form[name].value() for name in form.fields}
        self.assertEqual(values["type"], "income")
        self.assertEqual(values["amount"], Decimal("3200.50"))
        self.assertEqual(values["description"], "Salary")
        self.assertEqual(json.loads(values["tags"]), [{"value": "a, b"}])
        self.assertEqual(values["date"], timezone.localdate())
        self.assertIn(work, form.fields["category"].queryset)
        self.assertEqual(form["category"].initial, work)
        self.assertEqual(form["account"].initial, self.account)
        self.assertFalse(values["receipt"])

    def test_saving_adds_a_new_transaction(self):
        lunch = self.create_expenditure(description="Lunch")

        self.client.post(
            f"{reverse('transactions:create')}?repeat={lunch.pk}",
            {
                "type": "expenditure",
                "amount": "9.50",
                "account": self.account.pk,
                "description": "Lunch",
            },
        )

        self.assertEqual(self.user.transactions.count(), 2)
        lunch.refresh_from_db()
        self.assertEqual(lunch.amount, Decimal("100"))

    def test_a_closed_account_is_not_chosen(self):
        lunch = self.create_expenditure()
        self.account.is_active = False
        self.account.save()

        self.assertIsNone(self.form(lunch.pk)["account"].initial)

    def test_what_cannot_be_repeated(self):
        other = self.create_user("richard.roe@example.com", "password")
        theirs = self.create_expenditure(
            author=other, account=self.create_account(owner=other)
        )
        transfer = create_transfer(
            self.account, self.create_account(name="Savings"), Decimal("5")
        )
        for pk in (theirs.pk, uuid4(), "not-a-uuid", transfer.pk):
            with self.subTest(pk):
                self.form(pk, status=404)

    def test_the_link_is_on_the_detail_page(self):
        lunch = self.create_expenditure()

        response = self.client.get(lunch.get_absolute_url())

        self.assertContains(response, f"?repeat={lunch.pk}")
