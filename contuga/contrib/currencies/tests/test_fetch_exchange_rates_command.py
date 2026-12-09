from datetime import date
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase

from contuga.mixins import TestMixin

from .. import bnb
from ..models import ExchangeRate
from .test_bnb import EURO_CSV


@mock.patch("contuga.contrib.currencies.bnb.download")
class FetchExchangeRatesCommandTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.dollar = self.create_currency(name="US Dollar", code="USD")
        self.user.settings.base_currency = self.euro
        self.user.settings.save()

    def call(self, *args):
        stdout = StringIO()
        call_command("fetch_exchange_rates", *args, stdout=stdout)
        return stdout.getvalue()

    def test_fetches_and_saves_the_days_rates(self, download):
        download.return_value = EURO_CSV

        output = self.call("--date", "2026-12-08")

        download.assert_called_once_with(date(2026, 12, 8))
        self.assertIn("Saved 1 exchange rates for 2026-12-08.", output)
        rate = ExchangeRate.objects.get()
        self.assertEqual(
            (rate.from_currency, rate.to_currency, rate.date),
            (self.dollar, self.euro, date(2026, 12, 8)),
        )

    def test_defaults_to_today(self, download):
        download.return_value = EURO_CSV

        with mock.patch(
            "django.utils.timezone.localdate", return_value=date(2026, 12, 8)
        ):
            self.call()

        download.assert_called_once_with(date(2026, 12, 8))

    def test_nothing_published(self, download):
        download.return_value = ""

        output = self.call("--date", "2026-12-06")

        self.assertIn("BNB published no rates for that day.", output)
        self.assertFalse(ExchangeRate.objects.exists())

    def test_download_errors_fail_the_command(self, download):
        download.side_effect = bnb.BNBError("Couldn't reach BNB: timed out")

        with self.assertRaisesMessage(CommandError, "Couldn't reach BNB"):
            self.call()
