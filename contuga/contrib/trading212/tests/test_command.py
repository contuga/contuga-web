from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from contuga.mixins import TestMixin

from .. import services
from ..client import RateLimited, Trading212Error
from ..management.commands import sync_trading212
from ..models import Connection
from .utils import FakeTrading212, Trading212Mixin, item, order


class FlakyTrading212(FakeTrading212):
    """Refuses the first requests with a rate limit."""

    def __init__(self, refusals, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.refusals = refusals

    def history(self, kind, query=""):
        if self.refusals:
            self.refusals -= 1
            raise RateLimited("slow down", 7)
        return super().history(kind, query)


class SyncCommandTestCase(TestCase, TestMixin, Trading212Mixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Broker")
        self.connection = self.create_connection()
        services.link_accounts(self.connection, {"EUR": self.account})
        sleep = mock.patch.object(sync_trading212.time, "sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def run_command(self):
        out, err = StringIO(), StringIO()
        call_command("sync_trading212", stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def test_syncs_books_trades_and_offers_drafts(self):
        self.use(
            FakeTrading212(
                [item("t1", "500")], orders=[order("f1", "100.00")], page_size=1
            )
        )

        out, _err = self.run_command()

        self.assertIn("Synced 1 of 1", out)
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.queue, [])
        self.assertIsNotNone(self.connection.last_synced_at)
        self.assertEqual(self.connection.portfolio.snapshots.count(), 1)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("-100.00"))
        self.assertEqual(services.drafts(self.connection).count(), 1)

    def test_waits_out_rate_limits(self):
        self.use(FlakyTrading212(2, orders=[order("f1", "100.00")]))

        self.run_command()

        self.assertEqual(self.sleep.call_args_list, [mock.call(7), mock.call(7)])
        self.assertEqual(self.connection.portfolio.trades.count(), 1)

    def test_gives_up_after_too_many_refusals(self):
        self.use(FlakyTrading212(sync_trading212.MAX_REFUSALS + 1))

        _out, err = self.run_command()

        self.assertIn("slow down", err)
        self.assertFalse(self.connection.portfolio.trades.exists())

    def test_one_failing_connection_doesnt_stop_the_others(self):
        other = self.create_user(email="jane@example.com")
        self.create_connection(user=other)
        fakes = {
            self.user.pk: FakeTrading212(orders=[order("f1", "10")]),
            other.pk: FakeTrading212(),
        }
        fakes[other.pk].error = Trading212Error("Trading 212 can't be reached.")
        patcher = mock.patch.object(
            Connection, "client", lambda connection: fakes[connection.user_id]
        )
        patcher.start()
        self.addCleanup(patcher.stop)

        out, err = self.run_command()

        self.assertIn("Synced 1 of 2", out)
        self.assertIn("can't be reached", err)
        self.assertEqual(self.connection.portfolio.trades.count(), 1)
