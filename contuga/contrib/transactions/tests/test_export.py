import csv
import io
import json
from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from contuga.contrib.analytics.tests.utils import create_transfer
from contuga.mixins import TestMixin


class TransactionExportTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Wallet", currency=self.currency)
        self.client.force_login(self.user)

    def export(self, **params):
        response = self.client.get(reverse("transactions:export"), params)
        self.assertEqual(response.status_code, 200)
        content = b"".join(response.streaming_content).decode("utf-8")
        return response, content

    def rows(self, **params):
        _, content = self.export(**params)
        return list(csv.reader(io.StringIO(content.lstrip("﻿"))))

    def test_columns_and_values(self):
        food = self.create_category(name="Храна")
        trip = self.create_tag(name="Trip")
        home = self.create_tag(name="Home")
        self.create_expenditure(
            amount=Decimal("12.50"),
            category=food,
            tags=[trip, home],
            description='Lunch, "big" one',
            date=date(2025, 11, 3),
        )

        response, content = self.export()

        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn(
            'attachment; filename="transactions-', response["Content-Disposition"]
        )
        self.assertTrue(content.startswith("﻿"))
        header, row = self.rows()
        self.assertEqual(
            header,
            [
                "Date",
                "Type",
                "Amount",
                "Currency",
                "Account",
                "Category",
                "Tags",
                "Description",
                "Transfer",
            ],
        )
        self.assertEqual(
            row[:6], ["2025-11-03", "Expenditure", "12.50", "EUR", "Wallet", "Храна"]
        )
        self.assertEqual(sorted(row[6].split("; ")), ["Home", "Trip"])
        self.assertEqual(row[7:], ['Lunch, "big" one', "No"])

    def test_transfers_are_marked(self):
        savings = self.create_account(name="Savings", currency=self.currency)
        create_transfer(self.account, savings, Decimal("100"), date(2025, 11, 3))

        rows = self.rows()[1:]

        self.assertEqual(
            [(row[1], row[-1]) for row in rows],
            [("Expenditure", "Yes"), ("Income", "Yes")],
        )

    def test_follows_the_filters_and_isnt_paginated(self):
        for day in range(1, 26):
            self.create_income(amount=Decimal(day), date=date(2025, 11, day))
        self.create_expenditure(amount=Decimal("5"), date=date(2025, 11, 1))
        self.user.settings.transactions_per_page = 10
        self.user.settings.save()

        rows = self.rows(type="income")[1:]

        self.assertEqual(len(rows), 25)
        self.assertEqual({row[1] for row in rows}, {"Income"})
        # Oldest first.
        self.assertEqual(rows[0][0], "2025-11-01")

    def test_only_the_users_transactions(self):
        other_user = self.create_user(email="richard.roe@example.com")
        other_account = self.create_account(owner=other_user, currency=self.currency)
        self.create_income(
            amount=Decimal("999"), account=other_account, author=other_user
        )

        self.assertEqual(self.rows()[1:], [])

    def test_queries_dont_grow_with_rows(self):
        tag = self.create_tag(name="Trip")
        for day in range(1, 11):
            self.create_expenditure(
                amount=Decimal(day), tags=[tag], date=date(2025, 11, day)
            )

        with self.assertNumQueries(4):
            self.export()

    def test_requires_login(self):
        self.client.logout()

        response = self.client.get(reverse("transactions:export"))

        self.assertEqual(response.status_code, 302)

    def test_list_links_to_the_export_with_its_filters(self):
        response = self.client.get(reverse("transactions:list"), {"type": "income"})

        self.assertContains(response, f'{reverse("transactions:export")}?type=income')

    def test_formulas_are_exported_as_text(self):
        self.create_expenditure(
            amount=Decimal("1"), description="@SUM(A1:A9)", date=date(2025, 11, 3)
        )

        header, row = self.rows()

        self.assertEqual(row[header.index("Description")], "'@SUM(A1:A9)")
        self.assertEqual(row[2], "1.00")

    def test_headers_in_bulgarian(self):
        self.create_income(amount=Decimal("1"), date=date(2025, 11, 3))

        with translation.override("bg"):
            header, row = self.rows()

        self.assertEqual(header[:3], ["Дата", "Тип", "Сума"])
        self.assertEqual(row[2], "1.00")

    def test_a_transaction_with_several_chosen_tags_is_exported_once(self):
        tags = [self.create_tag(name="Trip"), self.create_tag(name="Home")]
        self.create_expenditure(tags=tags, description="Lunch")
        self.create_expenditure(description="Untagged")

        rows = self.rows(tags=json.dumps([{"value": tag.name} for tag in tags]))

        self.assertEqual([row[7] for row in rows[1:]], ["Lunch"])
