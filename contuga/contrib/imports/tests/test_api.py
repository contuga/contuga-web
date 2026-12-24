from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from contuga.contrib.transactions.constants import EXPENDITURE
from contuga.mixins import TestMixin

from .. import services
from ..models import ImportBatch

FIXTURES = Path(__file__).parent / "fixtures"


class ImportAPITestCase(APITestCase, TestMixin):
    def setUp(self):
        cache.clear()
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Revolut")
        self.groceries = self.create_category(
            name="Groceries", transaction_type=EXPENDITURE
        )
        token, _ = Token.objects.get_or_create(user=self.user)
        self.client = APIClient(HTTP_AUTHORIZATION="Token " + token.key)
        self.list_url = reverse("import-list")

    def link(self, name, obj):
        return "http://testserver" + reverse(f"{name}-detail", args=[obj.pk])

    def create(self, name="revolut.csv", data=None, account=None):
        data = data if data is not None else (FIXTURES / name).read_bytes()
        return self.client.post(
            self.list_url,
            {
                "account": self.link("account", account or self.account),
                "file": SimpleUploadedFile(name, data),
            },
            format="multipart",
        )

    def action(self, batch_url, name, data=None):
        url = batch_url.rstrip("/") + f"/{name}/"
        return self.client.post(url, data or {}, format="json")

    def test_requires_authentication(self):
        self.assertEqual(APIClient().get(self.list_url).status_code, 403)

    def test_create_reads_the_rows(self):
        response = self.create()

        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(body["status"], "draft")
        self.assertEqual(body["counts"], {"new": 7, "skipped": 3})
        self.assertEqual(body["missing"], [])
        self.assertEqual(len(body["rows"]), 10)
        self.assertEqual(body["mapping"]["preset"], "revolut")
        self.assertNotIn("table", body)

    def test_create_errors(self):
        other = self.create_user(email="richard.roe@example.com")
        cases = {
            "file": self.create("bad.csv", b"\x00\x01"),
            "account": self.create(account=self.create_account(owner=other)),
        }
        for field, response in cases.items():
            with self.subTest(field):
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json())
        self.assertFalse(ImportBatch.objects.exists())

    @override_settings(IMPORT_RATE_LIMIT=(1, 60))
    def test_rate_limit(self):
        self.create()

        self.assertEqual(self.create().status_code, 429)

    def test_mapping(self):
        url = self.create("utf8_bom.csv").json()["url"]
        mapping = {
            "header_row": 0,
            "date": 0,
            "description": [1, 2],
            "amount": 3,
            "date_format": "%m/%d/%Y",
        }

        response = self.action(url, "mapping", mapping)

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["counts"], {"new": 3})
        self.assertEqual(response.json()["rows"][0]["date"], "2026-03-04")

    def test_invalid_mapping(self):
        url = self.create("utf8_bom.csv").json()["url"]
        valid = {
            "header_row": 0,
            "date": 0,
            "description": [1],
            "amount": 3,
            "date_format": "%m/%d/%Y",
        }
        cases = {
            "column out of range": {"amount": 9},
            "twice": {"description": [0]},
            "no amount": {"amount": None},
            "amount and debit": {"debit": 2},
            "header too low": {"header_row": 9},
            "unknown format": {"date_format": "%Q"},
        }
        for case, changes in cases.items():
            with self.subTest(case):
                response = self.action(url, "mapping", {**valid, **changes})
                self.assertEqual(response.status_code, 400)

    def test_commit(self):
        body = self.create().json()
        lidl = next(i for i, row in enumerate(body["rows"]) if row["line"] == 3)

        response = self.action(
            body["url"],
            "commit",
            {
                "rows": [
                    {"index": 0, "include": False},
                    {
                        "index": lidl,
                        "include": True,
                        "category": str(self.groceries.pk),
                    },
                ],
                "tag": "november",
            },
        )

        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["status"], "imported")
        self.assertEqual(body["counts"]["imported"], 6)
        self.assertTrue(body["can_undo"])
        self.assertEqual(
            self.user.transactions.get(description="Lidl").category, self.groceries
        )
        self.assertEqual(self.action(body["url"], "commit").status_code, 400)

    def test_commit_of_a_batch_imported_meanwhile(self):
        url = self.create().json()["url"]

        with mock.patch.object(
            services, "commit", side_effect=ValueError("Only a draft can be imported.")
        ):
            response = self.action(url, "commit")

        self.assertEqual(response.status_code, 400)
        self.assertIn("Only a draft can be imported.", response.content.decode())

    def test_commit_needs_the_columns(self):
        url = self.create("utf8_bom.csv").json()["url"]

        self.assertEqual(self.action(url, "commit").status_code, 400)

    def test_commit_links_a_transfer(self):
        savings = self.create_account(name="Savings")
        other_half = self.create_income(
            amount=Decimal("10"), account=savings, date=date(2026, 11, 5)
        )
        body = self.create().json()
        index, row = next(
            (i, row) for i, row in enumerate(body["rows"]) if row["line"] == 4
        )
        self.assertEqual(row["state"], "transfer")

        self.action(
            body["url"],
            "commit",
            {"rows": [{"index": index, "include": True, "link": True}]},
        )

        other_half.refresh_from_db()
        self.assertIsNotNone(other_half.expenditure_counterpart)

    def test_undo(self):
        url = self.create().json()["url"]
        self.action(url, "commit")

        response = self.action(url, "undo")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "undone")
        self.assertFalse(self.user.transactions.exists())
        self.assertEqual(self.action(url, "undo").status_code, 400)

    def test_undo_after_thirty_days(self):
        url = self.create().json()["url"]
        self.action(url, "commit")
        ImportBatch.objects.update(imported_at=timezone.now() - timedelta(days=31))

        self.assertEqual(self.action(url, "undo").status_code, 400)
        self.assertEqual(self.user.transactions.count(), 7)

    def test_only_the_users_imports(self):
        url = self.create().json()["url"]
        other = self.create_user(email="richard.roe@example.com")
        token, _ = Token.objects.get_or_create(user=other)
        self.client = APIClient(HTTP_AUTHORIZATION="Token " + token.key)

        self.assertEqual(self.client.get(self.list_url).json()["count"], 0)
        self.assertEqual(self.client.get(url).status_code, 404)
        for name in ("mapping", "commit", "undo"):
            with self.subTest(name):
                self.assertEqual(self.action(url, name).status_code, 404)

    def test_no_updates_or_deletes(self):
        url = self.create().json()["url"]

        self.assertEqual(self.client.delete(url).status_code, 405)
        self.assertEqual(self.client.patch(url, {}).status_code, 405)
