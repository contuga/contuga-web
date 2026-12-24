from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.db import IntegrityError
from django.test import TestCase
from django.utils import timezone, translation

from contuga.mixins import TestMixin

from .. import parsing
from ..models import ImportBatch, fingerprints

FIXTURES = Path(__file__).parent / "fixtures"


def revolut_rows():
    table = parsing.read_table((FIXTURES / "revolut.csv").read_bytes())
    result = parsing.parse_rows(table, parsing.guess_mapping(table))
    return [row for row in result.rows if row.status == parsing.OK]


class FingerprintTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account()

    def test_identical_rows_in_one_file_differ(self):
        row = revolut_rows()[1]

        first, second = fingerprints(self.account, [row, row])

        self.assertNotEqual(first, second)
        self.assertEqual(len(first), 64)

    def test_stable_across_reads_and_languages(self):
        before = fingerprints(self.account, revolut_rows())
        with translation.override("bg"):
            after = fingerprints(self.account, revolut_rows())

        self.assertEqual(before, after)
        self.assertEqual(len(set(before)), len(before))

    def test_an_overlapping_statement_matches(self):
        rows = revolut_rows()

        later = fingerprints(self.account, rows[3:])

        self.assertEqual(later, fingerprints(self.account, rows)[3:])

    def test_per_account(self):
        rows = revolut_rows()
        other = self.create_account(name="Other")

        self.assertNotEqual(fingerprints(self.account, rows), fingerprints(other, rows))

    def test_unique_per_account(self):
        first = self.create_expenditure(amount=Decimal("1"))
        second = self.create_expenditure(amount=Decimal("2"))
        first.import_fingerprint = second.import_fingerprint = "a" * 64
        first.save()

        with self.assertRaises(IntegrityError):
            second.save()

    def test_many_transactions_without_a_fingerprint(self):
        for amount in (1, 2):
            self.create_expenditure(amount=Decimal(amount))

        self.assertEqual(self.user.transactions.count(), 2)


class ImportBatchTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account()

    def batch(self, **kwargs):
        return ImportBatch.objects.create(
            author=self.user, account=self.account, file_name="a.csv", **kwargs
        )

    def test_str_is_the_file_name(self):
        self.assertEqual(str(self.batch()), "a.csv")

    def test_undo_window(self):
        draft = self.batch()
        recent = self.batch(status=ImportBatch.IMPORTED, imported_at=timezone.now())
        old = self.batch(
            status=ImportBatch.IMPORTED,
            imported_at=timezone.now() - timedelta(days=30, minutes=1),
        )
        undone = self.batch(status=ImportBatch.UNDONE, imported_at=timezone.now())

        self.assertEqual(
            [batch.can_undo for batch in (draft, recent, old, undone)],
            [False, True, False, False],
        )

    def test_stale_drafts(self):
        stale = self.batch()
        ImportBatch.objects.filter(pk=stale.pk).update(
            created_at=timezone.now() - timedelta(hours=25)
        )
        self.batch()
        imported = self.batch(status=ImportBatch.IMPORTED)
        ImportBatch.objects.filter(pk=imported.pk).update(
            created_at=timezone.now() - timedelta(days=5)
        )

        self.assertEqual(list(ImportBatch.objects.stale_drafts()), [stale])

    def test_deleting_a_batch_keeps_its_transactions(self):
        batch = self.batch(status=ImportBatch.IMPORTED)
        transaction = self.create_expenditure(amount=Decimal("1"))
        transaction.import_batch = batch
        transaction.save()

        batch.delete()

        transaction.refresh_from_db()
        self.assertIsNone(transaction.import_batch)
