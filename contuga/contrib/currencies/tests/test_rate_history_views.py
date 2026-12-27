from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone, translation

from contuga.mixins import TestMixin

from ..models import ExchangeRate
from ..views import format_rate
from .test_bnb import EURO_CSV


class RateHistoryTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.dollar = self.create_currency(name="US Dollar", code="USD")
        self.pound = self.create_currency(name="Pound", code="GBP")
        self.user.settings.base_currency = self.euro
        self.user.settings.save()
        self.client.force_login(self.user)

    def create_rate(self, currency, rate, day):
        return self.create_exchange_rate(currency, self.euro, rate, day)


class RatesOnDateViewTestCase(RateHistoryTestCase):
    url = reverse("currencies:rates-on-date")

    def rows(self, base_currency, day):
        response = self.client.get(
            self.url, {"base_currency": base_currency.pk, "date": day}
        )
        self.assertEqual(response.context["form"].errors, {})
        return {
            row["currency"].code: (row["rate"], row["date"])
            for row in response.context["rows"]
        }

    def test_latest_rate_on_or_before_the_date(self):
        self.create_rate(self.dollar, "0.8", date(2026, 6, 5))
        self.create_rate(self.dollar, "0.9", date(2026, 6, 8))

        self.assertEqual(
            self.rows(self.euro, "2026-06-07"), {"USD": ("0.8", date(2026, 6, 5))}
        )
        self.assertEqual(
            self.rows(self.euro, "2026-06-08"), {"USD": ("0.9", date(2026, 6, 8))}
        )
        self.assertEqual(self.rows(self.euro, "2026-06-04"), {})

    def test_other_base_currency_is_calculated_through_the_euro(self):
        self.create_rate(self.dollar, "0.8", date(2026, 6, 5))
        self.create_rate(self.pound, "1.2", date(2026, 6, 4))

        self.assertEqual(
            self.rows(self.dollar, "2026-06-05"),
            {"EUR": ("1.25", date(2026, 6, 5)), "GBP": ("1.5", date(2026, 6, 4))},
        )

    def test_defaults_to_today_in_the_base_currency(self):
        self.create_rate(self.dollar, "0.8", timezone.localdate())

        response = self.client.get(self.url)

        self.assertContains(response, "1 USD = 0.8 EUR")
        self.assertContains(response, "1 EUR = 1.25 USD")
        self.assertEqual(response.context["missing"][0].name, "Pound")

    def test_rejects_future_dates_and_other_users_currencies(self):
        other_user = self.create_user(email="richard.roe@example.com")
        other = self.create_currency(author=other_user)

        response = self.client.get(
            self.url,
            {
                "base_currency": other.pk,
                "date": timezone.localdate() + timedelta(days=1),
            },
        )

        self.assertEqual(
            set(response.context["form"].errors), {"base_currency", "date"}
        )
        self.assertNotIn("rows", response.context)

    def test_includes_everything_published(self):
        ExchangeRate.objects.create(code="JPY", rate="0.005", date=date(2026, 6, 5))

        response = self.client.get(
            self.url, {"base_currency": "JPY", "date": "2026-06-05"}
        )
        self.assertContains(response, "1 EUR = 200 JPY")

        self.assertEqual(
            self.rows(self.euro, "2026-06-05"), {"JPY": ("0.005", date(2026, 6, 5))}
        )

    def test_needs_two_currencies(self):
        user = self.create_user(email="richard.roe@example.com")
        self.client.force_login(user)

        for name in ("rates-on-date", "rate-chart"):
            with self.subTest(name):
                response = self.client.get(reverse(f"currencies:{name}"))
                self.assertContains(response, "Add at least two currencies")

    def test_requires_login(self):
        self.client.logout()

        for name in ("rates-on-date", "rate-chart"):
            with self.subTest(name):
                response = self.client.get(reverse(f"currencies:{name}"))
                self.assertEqual(response.status_code, 302)

    @mock.patch("contuga.contrib.currencies.bnb.download", return_value=EURO_CSV)
    def test_fetches_the_rates_of_the_date(self, download):
        data = {"base_currency": self.dollar.pk, "date": "2026-12-08"}

        response = self.client.post(reverse("currencies:rate-fetch"), data)

        download.assert_called_once_with(date(2026, 12, 8))
        self.assertRedirects(
            response, f"{self.url}?base_currency={self.dollar.pk}&date=2026-12-08"
        )
        self.assertEqual(ExchangeRate.objects.count(), 5)

    @mock.patch("contuga.contrib.currencies.bnb.download", return_value="")
    def test_fetching_a_weekend_names_the_date(self, download):
        response = self.client.post(
            reverse("currencies:rate-fetch"),
            {"base_currency": self.euro.pk, "date": "2026-12-06"},
            follow=True,
        )

        self.assertContains(response, "has no rates for 12/06/2026.")

    @mock.patch("contuga.contrib.currencies.bnb.download")
    def test_does_not_fetch_an_invalid_date(self, download):
        response = self.client.post(
            reverse("currencies:rate-fetch"),
            {"base_currency": self.euro.pk, "date": "yesterday"},
        )

        self.assertRedirects(response, self.url)
        download.assert_not_called()


class RateChartViewTestCase(RateHistoryTestCase):
    url = reverse("currencies:rate-chart")

    def get(self, base_currency, *currencies, **kwargs):
        return self.client.get(
            self.url,
            {
                "base_currency": base_currency.pk,
                "currencies": [currency.pk for currency in currencies],
                "start_date": "2026-06-01",
                "end_date": "2026-06-30",
                **kwargs,
            },
        )

    def selected(self, response):
        return [
            currency.name
            for currency in response.context["form"].cleaned_data["currencies"]
        ]

    def publish(self, code, rate, day):
        ExchangeRate.objects.create(code=code, rate=Decimal(rate), date=day)

    def test_preselects_the_currencies_of_active_accounts(self):
        self.create_account(name="Dollars", currency=self.dollar)
        self.create_account(name="Euro", currency=self.euro)
        self.create_account(name="Old", currency=self.pound, is_active=False)

        response = self.client.get(self.url)

        self.assertEqual(self.selected(response), ["US Dollar"])
        self.user.settings.base_currency = self.pound
        self.user.settings.save()
        form = self.client.get(self.url).context["form"]
        # The pound is the user's too, but no active account is in it.
        self.assertEqual(
            [box.choice_label for box in form.own_checkboxes], ["Euro", "US Dollar"]
        )
        self.assertEqual(
            [box.choice_label for box in form.other_checkboxes], ["Pound (GBP)"]
        )

    def test_offers_published_currencies_the_user_does_not_have(self):
        for day, yen, dollar in ((1, "0.005", "0.8"), (2, "0.006", "0.8")):
            self.publish("JPY", yen, date(2026, 6, day))
            self.publish("USD", dollar, date(2026, 6, day))

        response = self.client.get(self.url)
        self.assertEqual(
            [box.choice_label for box in response.context["form"].other_checkboxes],
            ["Euro (EUR)", "Japanese yen (JPY)", "Pound (GBP)", "US Dollar (USD)"],
        )
        self.assertNotIn("Japanese yen", self.selected(response))

        data = {
            "base_currency": self.dollar.pk,
            "currencies": ["JPY"],
            "start_date": "2026-06-01",
            "end_date": "2026-06-30",
        }
        (line,) = self.client.get(self.url, data).context["chart"]
        self.assertEqual(line["label"], "JPY")
        self.assertEqual(
            [round(point["rate"], 6) for point in line["points"]], [0.00625, 0.0075]
        )

        # The other way round, with a base currency the user doesn't have.
        data.update(base_currency="JPY", currencies=[self.dollar.pk])
        (line,) = self.client.get(self.url, data).context["chart"]
        self.assertEqual(
            [round(p["rate"], 6) for p in line["points"]], [160, 133.333333]
        )

    def test_works_without_own_currencies(self):
        self.client.force_login(self.create_user(email="richard.roe@example.com"))
        for day in (1, 2):
            self.publish("USD", "0.8", timezone.localdate() - timedelta(days=day))

        response = self.client.get(self.url)

        self.assertEqual(self.selected(response), ["US dollar"])
        self.assertContains(response, 'id="rateChart"')

    def test_series_within_the_period(self):
        for day, rate in (
            (date(2026, 5, 31), "0.5"),
            (date(2026, 6, 1), "0.8"),
            (date(2026, 6, 15), "1"),
            (date(2026, 6, 30), "0.6"),
            (date(2026, 7, 1), "2"),
        ):
            self.create_rate(self.dollar, rate, day)

        response = self.get(self.euro, self.dollar, self.pound)

        (line,) = response.context["chart"]
        self.assertEqual(line["label"], "USD")
        self.assertEqual(
            [
                (point["date"], point["rate"], point["change"])
                for point in line["points"]
            ],
            [("2026-06-01", 0.8, 0), ("2026-06-15", 1, 25), ("2026-06-30", 0.6, -25)],
        )
        (row,) = response.context["rows"]
        self.assertEqual(
            (row["first"], row["last"], row["lowest"], row["highest"], row["change"]),
            ("0.8", "0.6", "0.6", "1", Decimal("-25")),
        )
        self.assertEqual(response.context["missing"][0].name, "Pound")
        self.assertContains(response, 'id="rateChart"')

    def test_two_currencies_need_both_rates_to_be_new(self):
        self.create_rate(self.dollar, "0.8", date(2026, 6, 1))
        self.create_rate(self.pound, "1.2", date(2026, 6, 1))
        # Without a new rate for the pound, this isn't one for GBP in USD.
        self.create_rate(self.dollar, "0.6", date(2026, 6, 2))
        self.create_rate(self.pound, "0.9", date(2026, 6, 3))

        (line,) = self.get(self.dollar, self.pound).context["chart"]

        self.assertEqual(
            [(point["date"], point["rate"]) for point in line["points"]],
            [("2026-06-01", 1.5), ("2026-06-03", 1.5)],
        )

    def test_defaults_to_the_other_currencies_over_the_last_year(self):
        today = timezone.localdate()
        self.create_rate(self.dollar, "0.8", today - timedelta(days=300))
        self.create_rate(self.dollar, "0.9", today)

        response = self.client.get(self.url)

        self.assertEqual(
            self.selected(response),
            ["Pound", "US Dollar"],
        )
        self.assertEqual(len(response.context["chart"][0]["points"]), 2)

    def test_one_rate_has_no_chart(self):
        self.create_rate(self.dollar, "0.8", date(2026, 6, 1))

        response = self.get(self.euro, self.dollar)

        self.assertNotContains(response, 'id="rateChart"')
        self.assertContains(response, "There is only one rate in this period")

    def test_leaves_out_the_base_currency(self):
        self.assertEqual(
            self.selected(self.get(self.euro, self.euro, self.dollar)),
            ["US Dollar"],
        )

    def test_errors(self):
        many = [
            self.create_currency(name=f"Currency {index}", code="")
            for index in range(9)
        ]
        tomorrow = timezone.localdate() + timedelta(days=1)
        for field, response in (
            ("currencies", self.get(self.euro)),
            ("currencies", self.get(self.euro, self.euro)),
            ("currencies", self.get(self.euro, *many)),
            ("start_date", self.get(self.euro, self.dollar, start_date="2026-07-01")),
            ("end_date", self.get(self.euro, self.dollar, end_date=tomorrow)),
        ):
            with self.subTest(field):
                self.assertEqual(set(response.context["form"].errors), {field})
                self.assertNotIn("chart", response.context)

    def test_in_bulgarian(self):
        self.create_rate(self.dollar, "0.8", date(2026, 6, 1))
        self.create_rate(self.dollar, "0.9", date(2026, 6, 2))

        with translation.override("bg"):
            url = reverse("currencies:rate-chart")
            response = self.client.get(
                url,
                {
                    "base_currency": self.euro.pk,
                    "currencies": [self.dollar.pk],
                    "start_date": "2026-06-01",
                    "end_date": "2026-06-30",
                },
            )

        self.assertContains(response, "Промени в курсовете")
        self.assertContains(response, "1 USD в EUR")


class FormatRateTestCase(TestCase):
    def test_six_significant_digits(self):
        for rate, expected in (
            ("0.9219988936", "0.921999"),
            ("0.0000501127", "0.0000501127"),
            ("1.2500000000", "1.25"),
            ("100", "100"),
            ("19955.0236", "19,955"),
            ("1234567.89", "1,234,568"),
        ):
            with self.subTest(rate):
                self.assertEqual(format_rate(Decimal(rate)), expected)
