from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from contuga.mixins import TestMixin

from .. import services
from ..client import EtoroError, RateLimited
from ..management.commands import sync_etoro
from .utils import EtoroMixin, FakeEtoro, closed, position


class FlakyEtoro(FakeEtoro):
    """Refuses the first requests with a rate limit."""

    def __init__(self, refusals, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.refusals = refusals

    def history(self, min_date, page):
        if self.refusals:
            self.refusals -= 1
            raise RateLimited("slow down", 7)
        return super().history(min_date, page)


class SyncCommandTestCase(TestCase, TestMixin, EtoroMixin):
    def setUp(self):
        self.user = self.create_user()
        self.dollar = self.create_currency(name="Dollar", code="USD")
        self.account = self.create_account(name="eToro", currency=self.dollar)
        self.connection = self.create_connection()
        services.link_account(self.connection, self.account)
        sleep = mock.patch.object(sync_etoro.time, "sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def run_command(self):
        out, err = StringIO(), StringIO()
        call_command("sync_etoro", stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def test_syncs_and_books(self):
        self.use(FlakyEtoro(2, positions=[position()], history=[closed()]))

        out, err = self.run_command()

        self.assertIn("Synced 1 of 1 eToro connections.", out)
        self.assertEqual(err, "")
        self.assertEqual(self.account.transactions.count(), 3)
        self.assertEqual(
            [call.args for call in self.sleep.call_args_list], [(7,), (7,)]
        )

    def test_gives_up_after_too_many_refusals(self):
        self.use(FlakyEtoro(sync_etoro.MAX_REFUSALS + 1))

        out, err = self.run_command()

        self.assertIn("Synced 0 of 1 eToro connections.", out)
        self.assertIn("slow down", err)

    def test_one_failure_doesnt_stop_the_others(self):
        fake = self.use(FakeEtoro())
        fake.error = EtoroError("eToro can't be reached.")

        out, err = self.run_command()

        self.assertIn("Synced 0 of 1 eToro connections.", out)
        self.assertIn("eToro can't be reached.", err)
