from datetime import date
from decimal import Decimal
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from contuga.contrib.categories.models import CategoryRule
from contuga.contrib.imports import services as import_services
from contuga.contrib.imports.models import ImportBatch, ImportProfile
from contuga.contrib.transactions.constants import INCOME
from contuga.mixins import TestMixin

from .. import services
from ..client import InvalidCredentials, Trading212Error
from ..models import Connection
from .utils import FakeTrading212, Trading212Mixin, dividend, item


class SyncTestCase(TestCase, TestMixin, Trading212Mixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Broker")
        self.connection = self.create_connection()

    def sync(self, steps=100):
        services.start(self.connection)
        self.run_steps(steps)

    def run_steps(self, steps=100):
        for _step in range(steps):
            if not self.connection.queue:
                break
            services.step(self.connection)
            self.connection.refresh_from_db()

    def references(self):
        return set(self.connection.entries.values_list("reference", flat=True))

    def draft(self):
        services.link_accounts(self.connection, {"EUR": self.account})
        services.build_drafts(self.connection)
        return services.drafts(self.connection).first()


class FetchTestCase(SyncTestCase):
    def test_reads_every_page(self):
        self.use(
            FakeTrading212(
                [item(f"t{n}", "1") for n in range(5, 0, -1)], [dividend("d1", "2.5")]
            )
        )

        self.sync()

        self.assertEqual(self.references(), {"t1", "t2", "t3", "t4", "t5", "d1"})
        self.assertEqual(self.connection.portfolio.total, Decimal("1200.50"))
        self.assertEqual(self.connection.portfolio.unrealised, Decimal("50"))
        self.assertIsNotNone(self.connection.last_synced_at)

    def test_the_next_sync_stops_at_known_entries(self):
        fake = self.use(FakeTrading212([item(f"t{n}", "1") for n in range(9, 0, -1)]))
        self.sync()
        fake.requests.clear()
        fake.lists["transactions"].insert(0, item("t10", "1"))

        self.sync()

        self.assertEqual(len(self.references()), 10)
        kinds = [kind for kind, _query in fake.requests]
        self.assertEqual(kinds.count("transactions"), 2)

    def test_an_interrupted_sync_leaves_no_gap(self):
        fake = self.use(FakeTrading212([item(f"t{n}", "1") for n in range(9, 0, -1)]))
        # Orders, portfolio and cash come first.
        self.sync(steps=5)
        self.assertEqual(len(self.references()), 4)
        self.assertIsNone(self.connection.last_synced_at)
        fake.lists["transactions"].insert(0, item("t10", "1"))

        self.sync(steps=1)
        self.sync()

        self.assertEqual(self.references(), {f"t{n}" for n in range(1, 11)})

    def test_a_failed_request_is_kept_for_the_next_try(self):
        fake = self.use(FakeTrading212([item("t1", "1")]))
        fake.error = Trading212Error("down")

        services.start(self.connection)
        with self.assertRaises(Trading212Error):
            services.step(self.connection)
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.queue[0], ["orders", ""])

        fake.error = None
        self.connection.refresh_from_db()
        self.run_steps()
        self.assertEqual(self.references(), {"t1"})

    def test_nothing_queued_asks_for_nothing(self):
        fake = self.use(FakeTrading212())

        self.assertEqual(services.step(self.connection), 0)

        self.assertEqual(fake.requests, [])

    def test_a_page_another_tab_already_read_is_not_saved_twice(self):
        self.use(FakeTrading212([item("t1", "20")]))
        services.start(self.connection)
        stale = Connection.objects.get(pk=self.connection.pk)
        services.step(self.connection)

        self.assertEqual(services.step(stale), 0)

        self.connection.refresh_from_db()
        self.assertEqual(len(self.connection.queue), len(services.FULL_PASS) - 1)

    def test_unexpected_entries(self):
        for broken in (
            {},
            {**item("t1", "1"), "dateTime": "yesterday"},
            {**item("t1", "1"), "amount": "a lot"},
        ):
            with self.subTest(broken):
                with self.assertRaises(Trading212Error):
                    services.read_entry(self.connection, "transactions", broken)


class DraftTestCase(SyncTestCase):
    def test_one_draft_for_each_linked_currency(self):
        self.create_currency(name="Dollar", code="USD")
        self.use(
            FakeTrading212(
                [
                    item("t3", "5", currency="USD"),
                    item("t2", "-20.00", type="WITHDRAW"),
                    item("t1", "0.129", type="INTEREST_ON_FREE_CASH"),
                ],
                [dividend("d1", "2.50")],
            )
        )
        self.sync()

        batch = self.draft()

        self.assertEqual(services.drafts(self.connection).count(), 1)
        self.assertEqual(
            [(r["description"], r["type"], r["amount"]) for r in batch.rows],
            [
                ("Trading 212 interest", "income", "0.13"),
                ("Trading 212 withdrawal", "expenditure", "20.00"),
                ("Dividend: Acme", "income", "2.50"),
            ],
        )
        self.assertEqual(services.currencies(self.connection), {"EUR": 3, "USD": 1})

    def test_zero_amounts_are_ignored(self):
        self.use(FakeTrading212([item("t1", "0", type="FEE")]))
        self.sync()

        self.assertIsNone(self.draft())
        self.assertEqual(services.currencies(self.connection), {"EUR": 0})

    @override_settings(TIME_ZONE="Europe/Sofia")
    def test_dates_are_local(self):
        self.use(
            FakeTrading212(
                [{**item("t1", "1"), "dateTime": "2026-11-10T23:30:00.000Z"}]
            )
        )
        self.sync()

        self.assertEqual(self.draft().rows[0]["date"], "2026-11-11")

    def test_times_without_a_zone_are_utc(self):
        self.use(
            FakeTrading212([{**item("t1", "1"), "dateTime": "2026-11-10T23:30:00"}])
        )
        self.sync()

        self.assertEqual(self.draft().rows[0]["date"], "2026-11-11")

    def test_import_and_sync_again(self):
        self.use(FakeTrading212([item("t2", "30"), item("t1", "20")]))
        self.sync()
        batch = self.draft()

        # The second row is left out.
        import_services.commit(batch, {1: (False, None, False)})

        transaction = self.user.transactions.get()
        self.assertEqual(
            (transaction.type, transaction.amount, transaction.date),
            (INCOME, Decimal("20"), date(2026, 11, 10)),
        )
        self.assertFalse(ImportProfile.objects.exists())
        self.sync()
        self.assertIsNone(self.draft())

    def test_undone_imports_are_offered_again(self):
        self.use(FakeTrading212([item("t1", "20")]))
        self.sync()
        batch = self.draft()
        import_services.commit(batch, {})
        import_services.undo(batch)

        self.assertEqual(self.draft().counts, {"new": 1})

    def test_reconnecting_finds_what_was_imported(self):
        self.use(FakeTrading212([item("t1", "20")]))
        self.sync()
        import_services.commit(self.draft(), {})
        services.disconnect(self.connection)
        self.assertEqual(self.user.transactions.count(), 1)

        self.connection = self.create_connection()
        self.sync()

        self.assertEqual(self.draft().counts, {"duplicate": 1})

    def test_drafts_are_replaced_and_can_expire(self):
        self.use(FakeTrading212([item("t1", "20")]))
        self.sync()
        first = self.draft()

        second = self.draft()

        self.assertFalse(ImportBatch.objects.filter(pk=first.pk).exists())
        second.delete()
        self.assertEqual(self.draft().counts, {"new": 1})

    def test_only_deposits_and_withdrawals_look_like_transfers(self):
        bank = self.create_account(name="Bank")
        for _n in range(2):
            self.create_expenditure(
                amount=Decimal("20"), account=bank, date=date(2026, 11, 9)
            )
        self.use(
            FakeTrading212(
                [item("t2", "20"), item("t1", "20", type="INTEREST_ON_FREE_CASH")]
            )
        )
        self.sync()

        states = {row["reference"]: row["state"] for row in self.draft().rows}

        self.assertEqual(states, {"t1": "new", "t2": "transfer"})

    def test_rules_suggest_categories(self):
        category = self.create_category(name="Interest")
        CategoryRule.objects.create(
            author=self.user,
            pattern="trading 212 interest",
            transaction_type=INCOME,
            category=category,
        )
        self.use(FakeTrading212([item("t1", "1", type="INTEREST_ON_FREE_CASH")]))
        self.sync()

        self.assertEqual(self.draft().rows[0]["category"], str(category.pk))


class ConversionTestCase(SyncTestCase):
    def setUp(self):
        super().setUp()
        dollar = self.create_currency(name="Dollar", code="USD")
        self.dollars = self.create_account(name="Dollars", currency=dollar)

    def sync_conversion(self, *extra):
        self.use(
            FakeTrading212(
                [
                    *extra,
                    item("in", "11", currency="USD"),
                    item("out", "-10", type="WITHDRAW"),
                ]
            )
        )
        self.sync()

    def build(self, **accounts):
        services.link_accounts(
            self.connection, accounts or {"EUR": self.account, "USD": self.dollars}
        )
        services.build_drafts(self.connection)
        return {
            batch.account.currency.code: batch
            for batch in services.drafts(self.connection)
        }

    def transactions(self):
        return {t.account.name: t for t in self.user.transactions.all()}

    def test_the_halves_are_linked_once_both_are_imported(self):
        for order in (("EUR", "USD"), ("USD", "EUR")):
            with self.subTest(order):
                self.sync_conversion()
                batches = self.build()
                self.assertEqual(batches["EUR"].counts, {"transfer": 1})
                self.assertEqual(
                    batches["EUR"].rows[0]["transfer"]["account"], "Dollars"
                )

                import_services.commit(batches[order[0]], {})
                self.assertFalse(
                    any(t.is_part_of_transfer for t in self.transactions().values())
                )
                import_services.commit(batches[order[1]], {})

                halves = self.transactions()
                self.assertEqual(
                    halves["Dollars"].expenditure_counterpart, halves["Broker"]
                )
                self.user.transactions.all().delete()
                services.disconnect(self.connection)
                self.connection = self.create_connection()

    def test_an_undone_half_is_linked_when_imported_again(self):
        self.sync_conversion()
        batches = self.build()
        for batch in batches.values():
            import_services.commit(batch, {})
        import_services.undo(batches["EUR"])
        self.assertFalse(self.transactions()["Dollars"].is_part_of_transfer)

        import_services.commit(self.build()["EUR"], {})

        self.assertTrue(self.transactions()["Dollars"].is_part_of_transfer)

    def test_the_user_can_keep_the_halves_apart(self):
        self.sync_conversion()
        for batch in self.build().values():
            import_services.commit(batch, {0: (True, None, False)})

        self.assertFalse(self.transactions()["Dollars"].is_part_of_transfer)

    def test_not_a_transfer_without_the_other_half(self):
        self.sync_conversion()
        self.assertEqual(self.build(EUR=self.account)["EUR"].counts, {"new": 1})

        # Left out of its import, so it's never going to be there.
        import_services.commit(self.build()["USD"], {0: (False, None, False)})
        self.assertEqual(self.build()["EUR"].counts, {"new": 1})

    def test_unclear_pairs_are_not_linked(self):
        cases = {
            "two deposits": [
                item("a", "11", currency="USD"),
                item("b", "5", currency="USD"),
                item("c", "-10", type="WITHDRAW"),
            ],
            "another moment": [
                item("a", "11", currency="USD", when="2026-11-11"),
                item("c", "-10", type="WITHDRAW"),
            ],
            "the same currency": [item("a", "10"), item("c", "-10", type="WITHDRAW")],
            "interest": [
                item("a", "11", currency="USD", type="INTEREST_ON_FREE_CASH"),
                item("c", "-10", type="WITHDRAW"),
            ],
        }
        for name, items in cases.items():
            with self.subTest(name):
                self.connection.entries.all().delete()
                self.use(FakeTrading212(items))
                self.sync()
                self.build()
                self.assertEqual(services.conversions(self.connection), {})


class ConnectTestCase(TestCase, TestMixin, Trading212Mixin):
    def setUp(self):
        self.user = self.create_user()

    def connect(self, external_id="7", **kwargs):
        with mock.patch(
            "contuga.contrib.trading212.client.Client.account",
            return_value=(external_id, "EUR"),
            **kwargs,
        ):
            return services.connect(self.user, "key-id", "very-secret")

    def test_the_keys_are_encrypted(self):
        connection = self.connect()

        connection.refresh_from_db()
        self.assertNotIn("key-id", connection.encrypted_key_id)
        self.assertNotIn("very-secret", connection.encrypted_secret)
        self.assertEqual(
            connection.client().authorization, "Basic a2V5LWlkOnZlcnktc2VjcmV0"
        )

    def test_nothing_is_saved_when_the_key_fails(self):
        with self.assertRaises(InvalidCredentials):
            self.connect(side_effect=InvalidCredentials("no"))

        self.assertFalse(Connection.objects.exists())

    def test_replace_the_keys(self):
        first = self.connect()

        self.assertEqual(self.connect().pk, first.pk)
        with self.assertRaises(ValidationError):
            self.connect(external_id="8")

    @override_settings(
        FIELD_ENCRYPTION_KEYS=["w2Yb0pYQf0m3n0oT0Zk3o4Wm3x3yq9m0oFJ0m0o2b3E="]
    )
    def test_unreadable_keys(self):
        connection = self.create_connection()
        with override_settings(
            FIELD_ENCRYPTION_KEYS=["zmrVwG0w3yAf8V7Yk3zq2rC0-ox_GSo8Z3qkmGJqkN8="]
        ):
            with self.assertRaises(InvalidCredentials):
                connection.client()


class StaleDraftTestCase(SyncTestCase):
    def test_entries_survive_an_expired_draft(self):
        self.use(FakeTrading212([item("t1", "20")]))
        self.sync()
        batch = self.draft()
        ImportBatch.objects.filter(pk=batch.pk).update(
            created_at=timezone.now() - timezone.timedelta(days=2)
        )

        ImportBatch.objects.stale_drafts().delete()

        self.assertEqual(services.currencies(self.connection), {"EUR": 1})
