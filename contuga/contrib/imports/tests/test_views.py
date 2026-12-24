from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation

from contuga.contrib.transactions.constants import EXPENDITURE
from contuga.mixins import TestMixin

from .. import parsing, services
from ..models import ImportBatch, ImportProfile

FIXTURES = Path(__file__).parent / "fixtures"


class ImportViewTestCase(TestCase, TestMixin):
    def setUp(self):
        cache.clear()
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Revolut")
        self.groceries = self.create_category(
            name="Groceries", transaction_type=EXPENDITURE
        )
        self.client.force_login(self.user)

    def upload(self, name="revolut.csv", data=None, account=None):
        data = data if data is not None else (FIXTURES / name).read_bytes()
        return self.client.post(
            reverse("imports:upload"),
            {
                "account": (account or self.account).pk,
                "file": SimpleUploadedFile(name, data),
            },
        )

    def batch(self):
        return ImportBatch.objects.latest("created_at")

    def imported(self):
        response = self.upload()
        batch = self.batch()
        self.client.post(response["Location"], self.all_rows(batch))
        batch.refresh_from_db()
        return batch

    def all_rows(self, batch, **extra):
        data = {}
        for index, row in enumerate(batch.rows):
            if row["include"]:
                data[f"include_{index}"] = "on"
            data[f"category_{index}"] = row["category"] or ""
        return {**data, **extra}


class UploadTestCase(ImportViewTestCase):
    def test_pages_require_login(self):
        self.client.logout()
        for name in ("imports:list", "imports:upload"):
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 302)

    def test_a_known_layout_goes_to_the_preview(self):
        response = self.upload()

        batch = self.batch()
        self.assertRedirects(response, reverse("imports:preview", args=[batch.pk]))
        self.assertEqual(batch.author, self.user)

    def test_unclear_columns_go_to_the_mapping(self):
        response = self.upload("utf8_bom.csv")

        self.assertRedirects(
            response, reverse("imports:mapping", args=[self.batch().pk])
        )

    def test_wrong_files(self):
        cases = {
            "statement.pdf": b"%PDF-1.4",
            "binary.csv": b"\x00\x01\x02",
            "empty.csv": b"",
        }
        for name, data in cases.items():
            with self.subTest(name):
                response = self.upload(name, data)
                self.assertEqual(response.status_code, 200)
                self.assertIn("file", response.context["form"].errors)
        self.assertFalse(ImportBatch.objects.exists())

    def test_a_file_over_the_size_limit(self):
        data = b"Date,Amount\n" + b"x" * parsing.MAX_BYTES

        response = self.upload("big.csv", data)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["form"].errors["file"], ["The file is larger than 2 MB."]
        )
        self.assertFalse(ImportBatch.objects.exists())

    @override_settings(IMPORT_RATE_LIMIT=(1, 60))
    def test_too_many_uploads(self):
        self.upload()

        response = self.upload()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["form"].non_field_errors(),
            ["Too many imports. Please try again later."],
        )
        self.assertEqual(ImportBatch.objects.count(), 1)

    def test_batch_pages_require_login(self):
        self.upload()
        batch = self.batch()
        self.client.logout()
        for name in ("mapping", "preview", "detail"):
            with self.subTest(name):
                response = self.client.get(reverse(f"imports:{name}", args=[batch.pk]))
                self.assertEqual(response.status_code, 302)
                self.assertIn("/users/login/", response["Location"])

    def test_another_users_account(self):
        other = self.create_user(email="richard.roe@example.com")
        response = self.upload(account=self.create_account(owner=other))

        self.assertIn("account", response.context["form"].errors)

    def test_the_account_can_be_preselected(self):
        response = self.client.get(
            reverse("imports:upload"), {"account": self.account.pk}
        )

        self.assertEqual(
            str(response.context["form"].initial["account"]), str(self.account.pk)
        )


class MappingTestCase(ImportViewTestCase):
    def mapping_data(self, **changes):
        data = {
            "header_row": 1,
            "column_0": "date",
            "column_1": "description",
            "column_2": "description",
            "column_3": "amount",
            "date_format": "%d/%m/%Y",
            "decimal_separator": ".",
        }
        return {**data, **changes}

    def test_shows_the_columns_and_a_sample(self):
        self.upload("utf8_bom.csv")

        response = self.client.get(reverse("imports:mapping", args=[self.batch().pk]))

        self.assertEqual(response.context["header"][:2], ["Date", "Payee"])
        self.assertEqual(len(response.context["sample"]), 3)
        self.assertEqual(response.context["form"].initial["column_3"], "amount")
        self.assertContains(response, 'id="ambiguousDates"')

    def test_choosing_the_columns(self):
        self.upload("utf8_bom.csv")
        batch = self.batch()

        response = self.client.post(
            reverse("imports:mapping", args=[batch.pk]), self.mapping_data()
        )

        self.assertRedirects(response, reverse("imports:preview", args=[batch.pk]))
        batch.refresh_from_db()
        self.assertEqual(batch.counts, {"new": 3})
        self.assertEqual(batch.rows[0]["date"], "2026-04-03")

    def test_invalid_choices(self):
        self.upload("utf8_bom.csv")
        url = reverse("imports:mapping", args=[self.batch().pk])
        cases = {
            "no date": {"column_0": ""},
            "two dates": {"column_1": "date"},
            "no description": {"column_1": "", "column_2": ""},
            "no amount": {"column_3": ""},
            "amount and debit": {"column_2": "debit"},
            "header too low": {"header_row": 99},
        }
        for case, changes in cases.items():
            with self.subTest(case):
                response = self.client.post(url, self.mapping_data(**changes))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)

    def test_no_ambiguity_without_a_date_column(self):
        self.upload("utf8_bom.csv")
        batch = self.batch()
        batch.mapping = {**batch.mapping, "date": None}
        batch.save()

        response = self.client.get(reverse("imports:mapping", args=[batch.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("dates_are_ambiguous", response.context)

    def test_only_drafts(self):
        batch = self.imported()

        response = self.client.get(reverse("imports:mapping", args=[batch.pk]))

        self.assertRedirects(response, reverse("imports:detail", args=[batch.pk]))


class PreviewTestCase(ImportViewTestCase):
    def test_shows_every_row(self):
        self.create_expenditure(amount=Decimal("3.50"), date=date(2026, 11, 8))
        self.upload()

        response = self.client.get(reverse("imports:preview", args=[self.batch().pk]))

        self.assertContains(response, 'class="list-group-item import-row', count=10)
        self.assertContains(response, "Not completed: PENDING.")
        self.assertContains(response, "Maybe entered already")
        self.assertContains(response, "Fee: Exchanged to USD")
        self.assertEqual(response.context["importable"], 7)

    def test_without_rows_the_columns_come_first(self):
        self.upload("utf8_bom.csv")
        batch = self.batch()

        response = self.client.get(reverse("imports:preview", args=[batch.pk]))

        self.assertRedirects(response, reverse("imports:mapping", args=[batch.pk]))

    def test_a_batch_imported_meanwhile_ends_up_at_its_detail(self):
        self.upload()
        batch = self.batch()

        def imported_elsewhere(*args, **kwargs):
            ImportBatch.objects.filter(pk=batch.pk).update(status=ImportBatch.IMPORTED)
            raise ValueError

        with mock.patch.object(services, "commit", side_effect=imported_elsewhere):
            response = self.client.post(
                reverse("imports:preview", args=[batch.pk]),
                self.all_rows(batch),
            )

        self.assertRedirects(
            response,
            reverse("imports:preview", args=[batch.pk]),
            fetch_redirect_response=False,
        )
        self.assertRedirects(
            self.client.get(response["Location"]),
            reverse("imports:detail", args=[batch.pk]),
            fetch_redirect_response=False,
        )

    def test_import(self):
        response = self.upload()
        batch = self.batch()
        lidl = next(i for i, row in enumerate(batch.rows) if row["line"] == 3)
        data = self.all_rows(
            batch, **{f"category_{lidl}": str(self.groceries.pk), "tag": "november"}
        )
        del data["include_0"]

        response = self.client.post(response["Location"], data, follow=True)

        self.assertRedirects(response, reverse("imports:detail", args=[batch.pk]))
        self.assertContains(response, "6 transactions were imported.")
        transactions = self.user.transactions.all()
        self.assertEqual(transactions.count(), 6)
        self.assertEqual(transactions.get(description="Lidl").category, self.groceries)
        self.assertFalse(transactions.filter(description="Top-up by *1234").exists())
        self.assertEqual(
            set(transactions.values_list("tags__name", flat=True)), {"november"}
        )
        self.assertTrue(ImportProfile.objects.filter(account=self.account).exists())

    def test_import_a_long_statement(self):
        lines = [f"2026-11-{n % 28 + 1:02},Shop {n},-1.00" for n in range(600)]
        response = self.upload(
            "long.csv", "\n".join(["Date,Description,Amount", *lines]).encode()
        )

        self.client.post(response["Location"], self.all_rows(self.batch()))

        self.assertEqual(self.user.transactions.count(), 600)

    def test_link_a_transfer(self):
        savings = self.create_account(name="Savings")
        other_half = self.create_income(
            amount=Decimal("10"), account=savings, date=date(2026, 11, 5)
        )
        response = self.upload()
        batch = self.batch()
        index = next(i for i, row in enumerate(batch.rows) if row["line"] == 4)

        preview = self.client.get(response["Location"])
        self.assertContains(preview, "Looks like a transfer to Savings on 2026-11-05.")
        self.assertContains(preview, "1 looks like a transfer")

        self.client.post(
            response["Location"], self.all_rows(batch, **{f"link_{index}": "on"})
        )

        other_half.refresh_from_db()
        self.assertEqual(
            other_half.expenditure_counterpart.description, "Transfer to Ivan Petrov"
        )

    def test_in_bulgarian(self):
        with translation.override("bg"):
            response = self.upload()
            preview = self.client.get(response["Location"])

        self.assertContains(preview, "Проверете редовете")
        self.assertContains(preview, "7 нови")
        self.assertContains(preview, "Не е завършена: PENDING.")
        self.assertContains(preview, "Такса: Exchanged to USD")

    def test_another_users_batch_is_404(self):
        self.upload()
        batch = self.batch()
        other = self.create_user(email="richard.roe@example.com")
        self.client.force_login(other)

        for name in ("preview", "mapping", "detail", "undo"):
            with self.subTest(name):
                url = reverse(f"imports:{name}", args=[batch.pk])
                self.assertEqual(self.client.get(url).status_code, 404)
        response = self.client.post(reverse("imports:preview", args=[batch.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertFalse(other.transactions.exists())


class DetailAndUndoTestCase(ImportViewTestCase):
    def test_detail(self):
        batch = self.imported()

        response = self.client.get(reverse("imports:detail", args=[batch.pk]))

        self.assertContains(response, "7 transactions imported.")
        self.assertContains(response, f"?import_batch={batch.pk}")
        self.assertContains(response, reverse("imports:undo", args=[batch.pk]))

    def test_the_transactions_list_filters_by_import(self):
        self.create_expenditure(amount=Decimal("1"), description="By hand")
        batch = self.imported()

        response = self.client.get(
            reverse("transactions:list"), {"import_batch": batch.pk}
        )

        self.assertNotContains(response, "By hand")
        self.assertContains(response, "Coffee Corner")

    def test_undo(self):
        batch = self.imported()
        url = reverse("imports:undo", args=[batch.pk])

        self.assertContains(self.client.get(url), "Delete the 7 transactions")
        response = self.client.post(url, follow=True)

        self.assertRedirects(response, reverse("imports:detail", args=[batch.pk]))
        self.assertContains(response, "7 transactions were deleted.")
        self.assertFalse(self.user.transactions.exists())
        self.assertNotContains(response, url)

    def test_undo_lists_changed_transactions(self):
        batch = self.imported()
        lidl = batch.transactions.get(description="Lidl")
        lidl.description = "Lidl, edited"
        lidl.save()
        batch.transactions.filter(pk=lidl.pk).update(
            updated_at=timezone.now() + timedelta(minutes=1)
        )

        response = self.client.get(reverse("imports:undo", args=[batch.pk]))

        self.assertContains(response, 'id="changedSinceImport"')
        self.assertContains(response, "Lidl, edited")

    def test_no_undo_after_thirty_days(self):
        batch = self.imported()
        ImportBatch.objects.filter(pk=batch.pk).update(
            imported_at=timezone.now() - timedelta(days=31)
        )

        response = self.client.post(
            reverse("imports:undo", args=[batch.pk]), follow=True
        )

        self.assertContains(response, "can no longer be undone")
        self.assertEqual(self.user.transactions.count(), 7)

    def test_history(self):
        batch = self.imported()
        self.upload()  # A draft isn't listed.
        other = self.create_user(email="richard.roe@example.com")
        ImportBatch.objects.create(
            author=other, account=self.create_account(owner=other), file_name="theirs"
        )

        response = self.client.get(reverse("imports:list"))

        self.assertEqual(list(response.context["batches"]), [batch])
        self.assertContains(response, "7 transactions")

    def test_services_and_pages_agree_on_what_can_be_imported(self):
        self.upload()
        batch = self.batch()

        self.assertEqual(
            sum(1 for row in batch.rows if services.importable(row)),
            self.client.get(reverse("imports:preview", args=[batch.pk])).context[
                "importable"
            ],
        )
