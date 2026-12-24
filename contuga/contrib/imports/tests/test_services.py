from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from contuga.contrib.categories.models import CategoryRule
from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.contrib.transactions.models import Transaction
from contuga.mixins import TestMixin

from .. import parsing, services
from ..models import ImportBatch, ImportProfile

FIXTURES = Path(__file__).parent / "fixtures"


def upload(name, data=None):
    return SimpleUploadedFile(name, data or (FIXTURES / name).read_bytes())


class ImportTestCase(TestCase, TestMixin):
    def setUp(self):
        cache.clear()
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Revolut")
        self.groceries = self.create_category(
            name="Groceries", transaction_type=EXPENDITURE
        )

    def start(self, name="revolut.csv", data=None, account=None):
        return services.start(self.user, account or self.account, upload(name, data))

    def states(self, batch):
        return [(row["line"], row["state"]) for row in batch.rows]

    def balance(self):
        self.account.refresh_from_db()
        return self.account.balance


class StartTestCase(ImportTestCase):
    def test_a_known_layout_is_read_straight_away(self):
        batch = self.start()

        self.assertEqual(batch.status, ImportBatch.DRAFT)
        self.assertEqual(batch.file_name, "revolut.csv")
        self.assertEqual(
            batch.counts, {"new": 7, "skipped": 3}, [r["line"] for r in batch.rows]
        )
        self.assertEqual(batch.warnings, [])

    def test_unclear_columns_wait_for_the_user(self):
        batch = self.start("utf8_bom.csv")

        self.assertEqual(batch.rows, [])
        self.assertTrue(batch.table)
        self.assertIn("the date format", services.get_mapping(batch).missing())

        mapping = services.get_mapping(batch)
        mapping.date_format = "%m/%d/%Y"
        services.prepare(batch, mapping)

        self.assertEqual(batch.counts, {"new": 3})

    def test_a_file_that_cant_be_read(self):
        with self.assertRaises(parsing.ParseError):
            self.start("bad.csv", b"\x00\x01")

        self.assertFalse(ImportBatch.objects.exists())

    def test_stale_drafts_are_cleared(self):
        old = self.start()
        ImportBatch.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=2)
        )

        self.start()

        self.assertFalse(ImportBatch.objects.filter(pk=old.pk).exists())

    def test_a_remembered_header_row_beyond_the_file_is_ignored(self):
        ImportProfile.objects.create(
            author=self.user,
            account=self.account,
            mapping={**parsing.Mapping(header_row=99).as_dict(), "header": ["Date"]},
        )

        batch = self.start()

        self.assertEqual(services.get_mapping(batch).header_row, 0)
        self.assertEqual(services.get_mapping(batch).preset, "revolut")

    @override_settings(IMPORT_RATE_LIMIT=(1, 60))
    def test_rate_limit(self):
        self.start()

        with self.assertRaises(services.RateLimited):
            self.start()

    def test_the_accounts_mapping_is_reused_for_the_same_header(self):
        batch = self.start("utf8_bom.csv")
        mapping = services.get_mapping(batch)
        mapping.date_format = "%m/%d/%Y"
        mapping.inverted = True
        services.commit(services.prepare(batch, mapping), {})

        again = self.start("utf8_bom.csv")

        self.assertTrue(services.get_mapping(again).inverted)
        self.assertEqual(again.counts, {"duplicate": 3})

        other_header = (
            (FIXTURES / "utf8_bom.csv").read_bytes().replace(b"Payee", b"Who")
        )
        self.assertFalse(
            services.get_mapping(self.start("b.csv", other_header)).inverted
        )


class ClassifyTestCase(ImportTestCase):
    def test_rows_imported_before_are_duplicates(self):
        services.commit(self.start(), {})
        lines = (FIXTURES / "revolut.csv").read_bytes().splitlines()
        overlapping = b"\n".join([lines[0], *lines[2:], b""])

        batch = self.start("later.csv", overlapping)

        self.assertEqual(batch.counts, {"duplicate": 6, "skipped": 3})
        self.assertFalse(any(row["include"] for row in batch.rows))

    def test_a_transaction_entered_by_hand(self):
        by_hand = self.create_expenditure(
            amount=Decimal("22.36"), date=date(2026, 11, 6), description="Lidl shop"
        )
        self.create_expenditure(amount=Decimal("22.36"), date=date(2026, 11, 9))

        batch = self.start()

        row = next(row for row in batch.rows if row["line"] == 3)
        self.assertEqual(row["state"], services.MAYBE_ENTERED)
        self.assertFalse(row["include"])
        self.assertEqual(
            row["match"],
            {"pk": str(by_hand.pk), "date": "2026-11-06", "description": "Lidl shop"},
        )

    def test_each_entered_transaction_matches_one_row(self):
        self.create_expenditure(amount=Decimal("3.50"), date=date(2026, 11, 8))

        batch = self.start()

        coffees = [row["state"] for row in batch.rows if row["line"] in (8, 9)]
        self.assertEqual(coffees, [services.MAYBE_ENTERED, services.NEW])

    def test_other_accounts_and_types_dont_match(self):
        self.create_expenditure(
            amount=Decimal("22.36"),
            date=date(2026, 11, 4),
            account=self.create_account(name="Cash"),
        )
        self.create_income(amount=Decimal("22.36"), date=date(2026, 11, 4))

        batch = self.start()

        self.assertNotIn(services.MAYBE_ENTERED, batch.counts)

    def test_rules_suggest_categories_and_tags(self):
        rule = CategoryRule.objects.create(
            author=self.user, pattern="coffee", category=self.groceries
        )
        food = self.create_tag(name="food")
        rule.tags.add(food)

        batch = self.start()

        coffee = next(row for row in batch.rows if row["line"] == 8)
        self.assertEqual(
            (coffee["category"], coffee["rule"], coffee["tags"]),
            (str(self.groceries.pk), rule.pk, [str(food.pk)]),
        )

    def test_another_currency(self):
        account = self.create_account(
            name="Leva", currency=self.create_currency(name="Lev", code="BGN")
        )

        batch = self.start(account=account)

        self.assertEqual(batch.counts, {"error": 6, "skipped": 3})


class CommitTestCase(ImportTestCase):
    def test_import(self):
        self.create_income(amount=Decimal("10"))
        batch = self.start()

        created = services.commit(batch, {}, tag_name="import-2026-11")

        self.assertEqual(len(created), 7)
        self.assertEqual(self.balance(), Decimal("10") + Decimal("40.44"))
        batch.refresh_from_db()
        self.assertEqual(batch.status, ImportBatch.IMPORTED)
        self.assertIsNotNone(batch.imported_at)
        self.assertEqual(batch.counts["imported"], 7)
        self.assertEqual((batch.rows, batch.table), ([], []))

        fee = Transaction.objects.get(description="Fee: Exchanged to USD")
        self.assertEqual(
            (fee.type, fee.amount, fee.date, fee.import_batch),
            (EXPENDITURE, Decimal("0.20"), date(2026, 11, 7), batch),
        )
        self.assertEqual(
            set(batch.transactions.values_list("tags__name", flat=True)),
            {"import-2026-11"},
        )
        self.assertTrue(ImportProfile.objects.filter(account=self.account).exists())

    def test_choices(self):
        salary = self.create_category(name="Salary", transaction_type=INCOME)
        theirs = self.create_category(
            author=self.create_user(email="richard.roe@example.com")
        )
        batch = self.start()
        index = {
            row["line"]: i for i, row in enumerate(batch.rows) if not row["is_fee"]
        }

        services.commit(
            batch,
            {
                index[2]: (True, str(salary.pk), False),
                index[3]: (True, str(self.groceries.pk), False),
                index[4]: (False, None, False),
                index[6]: (True, str(salary.pk), False),
                index[8]: (True, str(theirs.pk), False),
            },
        )

        def category(line):
            fingerprint = batch.rows[index[line]]["fingerprint"]
            return Transaction.objects.get(import_fingerprint=fingerprint).category

        self.assertEqual(category(2), salary)
        self.assertEqual(category(3), self.groceries)
        self.assertFalse(
            Transaction.objects.filter(description="Transfer to Ivan Petrov").exists()
        )
        # An income category for an expenditure, and another user's category.
        self.assertIsNone(category(6))
        self.assertIsNone(category(8))

    def test_rows_that_cant_be_imported_stay_out(self):
        self.create_expenditure(amount=Decimal("3.50"), date=date(2026, 11, 8))
        batch = self.start()
        everything = {index: (True, None, False) for index in range(len(batch.rows))}

        created = services.commit(batch, everything)

        # The skipped rows stay out; the one maybe entered by hand goes in when
        # the user asks for it.
        self.assertEqual(len(created), 7)

    def test_rows_imported_meanwhile_stay_out(self):
        first, second = self.start(), self.start()
        services.commit(first, {})

        self.assertEqual(services.commit(second, {}), [])

    def test_only_a_draft(self):
        batch = self.start()
        services.commit(batch, {})

        with self.assertRaises(ValueError):
            services.commit(batch, {})

    def test_rule_hits(self):
        rule = CategoryRule.objects.create(
            author=self.user, pattern="coffee", category=self.groceries
        )
        batch = self.start()
        coffee = next(i for i, row in enumerate(batch.rows) if row["line"] == 9)

        services.commit(batch, {coffee: (True, None, False)})

        rule.refresh_from_db()
        self.assertEqual(rule.hits, 1)


class UndoTestCase(ImportTestCase):
    def test_undo(self):
        self.create_income(amount=Decimal("10"))
        batch = self.start()
        services.commit(batch, {}, tag_name="import")
        batch.refresh_from_db()

        self.assertEqual(services.undo(batch), 7)

        self.assertEqual(self.balance(), Decimal("10"))
        batch.refresh_from_db()
        self.assertEqual(batch.status, ImportBatch.UNDONE)
        self.assertEqual(batch.counts["undone"], 7)
        with self.assertRaises(ValueError):
            services.undo(batch)

    def test_after_thirty_days(self):
        batch = self.start()
        services.commit(batch, {})
        ImportBatch.objects.filter(pk=batch.pk).update(
            imported_at=timezone.now() - timedelta(days=31)
        )
        batch.refresh_from_db()

        with self.assertRaises(ValueError):
            services.undo(batch)
        self.assertEqual(batch.transactions.count(), 7)

    def test_changed_transactions_are_listed(self):
        batch = self.start()
        services.commit(batch, {})
        batch.refresh_from_db()
        edited = batch.transactions.get(description="Lidl")
        Transaction.objects.filter(pk=edited.pk).update(
            updated_at=timezone.now() + timedelta(minutes=1)
        )

        self.assertEqual(services.changed_since_import(batch), [edited])

    def test_the_users_half_of_a_transfer_stays(self):
        batch = self.start()
        services.commit(batch, {})
        batch.refresh_from_db()
        imported = batch.transactions.get(description="Transfer to Ivan Petrov")
        savings = self.create_account(name="Savings")
        entered = self.create_income(amount=Decimal("10"), account=savings)
        entered.expenditure_counterpart = imported
        entered.save()

        services.undo(batch)

        entered.refresh_from_db()
        self.assertIsNone(entered.expenditure_counterpart)


class TransferTestCase(ImportTestCase):
    def setUp(self):
        super().setUp()
        self.savings = self.create_account(name="Savings")
        self.bank = self.create_account(name="Bank card")

    def row(self, batch, line):
        return next(
            (i, row)
            for i, row in enumerate(batch.rows)
            if row["line"] == line and not row["is_fee"]
        )

    def test_the_other_half_in_another_account(self):
        other_half = self.create_income(
            amount=Decimal("10"), account=self.savings, date=date(2026, 11, 7)
        )

        _index, row = self.row(self.start(), 4)

        self.assertEqual(row["state"], services.TRANSFER)
        self.assertTrue(row["include"])
        self.assertFalse(row["link"])
        self.assertEqual(
            row["transfer"],
            {
                "pk": str(other_half.pk),
                "account": "Savings",
                "date": "2026-11-07",
                "description": "Transaction description",
            },
        )

    def test_what_isnt_the_other_half(self):
        lev = self.create_currency(name="Lev", code="BGN")
        cases = {
            "same type": dict(account=self.savings, type=EXPENDITURE),
            "same account": dict(account=self.account),
            "too late": dict(account=self.savings, date=date(2026, 11, 8)),
            "other amount": dict(account=self.savings, amount=Decimal("10.01")),
            "other currency": dict(
                account=self.create_account(name="Leva", currency=lev)
            ),
        }
        for case, values in cases.items():
            with self.subTest(case):
                values = {
                    "amount": Decimal("10"),
                    "date": date(2026, 11, 5),
                    "type": INCOME,
                    **values,
                }
                transaction = self.create_transaction(
                    amount=values["amount"],
                    type=values["type"],
                    account=values["account"],
                    date=values["date"],
                )
                _index, row = self.row(self.start(), 4)
                self.assertNotEqual(row["state"], services.TRANSFER)
                transaction.delete()

    def test_an_existing_transfer_isnt_matched(self):
        income = self.create_income(
            amount=Decimal("10"), account=self.savings, date=date(2026, 11, 5)
        )
        income.expenditure_counterpart = self.create_expenditure(
            amount=Decimal("10"), account=self.bank, date=date(2026, 11, 5)
        )
        income.save()

        _index, row = self.row(self.start(), 4)

        self.assertNotEqual(row["state"], services.TRANSFER)

    def test_link_money_out(self):
        other_half = self.create_income(
            amount=Decimal("10"), account=self.savings, date=date(2026, 11, 5)
        )
        batch = self.start()
        index, _row = self.row(batch, 4)

        services.commit(batch, {index: (True, str(self.groceries.pk), True)})

        other_half.refresh_from_db()
        imported = other_half.expenditure_counterpart
        self.assertEqual(imported.description, "Transfer to Ivan Petrov")
        self.assertEqual(imported.account, self.account)
        self.assertIsNone(imported.category)
        self.assertTrue(imported.is_part_of_transfer)

    def test_link_money_in(self):
        other_half = self.create_expenditure(
            amount=Decimal("100"), account=self.bank, date=date(2026, 11, 3)
        )
        batch = self.start()
        index, _row = self.row(batch, 2)

        services.commit(batch, {index: (True, None, True)})

        imported = batch.transactions.get(description="Top-up by *1234")
        self.assertEqual(imported.expenditure_counterpart, other_half)

    def test_not_linked_unless_asked(self):
        other_half = self.create_income(
            amount=Decimal("10"), account=self.savings, date=date(2026, 11, 5)
        )
        batch = self.start()

        services.commit(batch, {})

        other_half.refresh_from_db()
        self.assertIsNone(other_half.expenditure_counterpart)

    def test_the_other_half_paired_meanwhile(self):
        other_half = self.create_income(
            amount=Decimal("10"), account=self.savings, date=date(2026, 11, 5)
        )
        batch = self.start()
        index, _row = self.row(batch, 4)
        meanwhile = self.create_expenditure(amount=Decimal("10"), account=self.bank)
        other_half.expenditure_counterpart = meanwhile
        other_half.save()

        services.commit(batch, {index: (True, None, True)})

        other_half.refresh_from_db()
        self.assertEqual(other_half.expenditure_counterpart, meanwhile)

    def test_balances(self):
        self.create_income(
            amount=Decimal("10"), account=self.savings, date=date(2026, 11, 5)
        )
        batch = self.start()
        index, _row = self.row(batch, 4)

        services.commit(batch, {index: (True, None, True)})

        self.savings.refresh_from_db()
        self.assertEqual(self.balance(), Decimal("40.44"))
        self.assertEqual(self.savings.balance, Decimal("10"))
