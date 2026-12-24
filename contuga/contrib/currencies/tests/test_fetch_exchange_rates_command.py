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

    def test_warns_about_rates_too_small_to_store(self, download):
        tiny = self.create_currency(name="Tiny", code="TNY")
        download.return_value = (
            EURO_CSV + "08.12.2026,Tiny,TNY,100000000000,0.00000000001\n"
        )

        output = self.call("--date", "2026-12-08")

        self.assertIn(f"Skipped TNY for {self.user}: the rate", output)
        self.assertIn("rounds to zero.", output)
        self.assertFalse(ExchangeRate.objects.filter(from_currency=tiny).exists())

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

        self.assertIn("2026-12-06: BNB published no rates.", output)
        self.assertFalse(ExchangeRate.objects.exists())

    def test_download_errors_fail_the_command(self, download):
        download.side_effect = bnb.BNBError("Couldn't reach BNB: timed out")

        with self.assertRaisesMessage(CommandError, "Couldn't reach BNB"):
            self.call()

    @mock.patch(
        "contuga.contrib.currencies.management.commands.fetch_exchange_rates.time.sleep"
    )
    def test_fetches_a_range_of_working_days(self, sleep, download):
        download.side_effect = lambda day: EURO_CSV.replace(
            "08.12.2026", day.strftime("%d.%m.%Y")
        )

        output = self.call("--from", "2026-12-04", "--to", "2026-12-08")

        # Friday, Monday and Tuesday: the weekend is skipped.
        self.assertEqual(
            [call.args[0] for call in download.call_args_list],
            [date(2026, 12, 4), date(2026, 12, 7), date(2026, 12, 8)],
        )
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(
            sorted(ExchangeRate.objects.values_list("date", flat=True)),
            [date(2026, 12, 4), date(2026, 12, 7), date(2026, 12, 8)],
        )
        self.assertIn("Saved 1 exchange rates for 2026-12-08.", output)

    @mock.patch(
        "contuga.contrib.currencies.management.commands.fetch_exchange_rates.time.sleep"
    )
    def test_range_continues_past_failures(self, sleep, download):
        def fetch(day):
            if day == date(2026, 12, 7):
                raise bnb.BNBError("Couldn't reach BNB: timed out")
            return EURO_CSV.replace("08.12.2026", day.strftime("%d.%m.%Y"))

        download.side_effect = fetch

        with self.assertRaisesMessage(
            CommandError, "Couldn't fetch 1 of 3 days: 2026-12-07"
        ):
            self.call("--from", "2026-12-04", "--to", "2026-12-08")

        self.assertEqual(ExchangeRate.objects.count(), 2)

    def test_invalid_options(self, download):
        cases = {
            ("--date", "2026-12-08", "--from", "2026-12-01"): "Use either --date",
            ("--to", "2026-12-08"): "--to needs --from",
            ("--from", "2026-12-09", "--to", "2026-12-08"): "--from has to be before",
        }

        for args, message in cases.items():
            with self.subTest(args):
                with self.assertRaisesMessage(CommandError, message):
                    self.call(*args)

        download.assert_not_called()
