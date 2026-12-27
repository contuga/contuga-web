from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase

from contuga.mixins import TestMixin

from ..models import ExchangeRate
from ..rates import get_rate_history, get_rates_to


class RatesTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.lev = self.create_currency(name="Lev", code="BGN")
        self.dollar = self.create_currency(name="US Dollar", code="USD")

    def rate(self, from_currency, to_currency, rate, day):
        return self.create_exchange_rate(from_currency, to_currency, rate, day)

    def test_base_currency_is_worth_one(self):
        self.assertEqual(
            get_rates_to(self.user, self.euro, date(2025, 11, 1)),
            {self.euro.pk: Decimal("1")},
        )

    def test_latest_rate_on_or_before_the_date(self):
        self.rate(self.dollar, self.euro, "0.90", date(2025, 10, 1))
        self.rate(self.dollar, self.euro, "0.95", date(2025, 11, 1))
        self.rate(self.dollar, self.euro, "0.99", date(2025, 11, 2))

        with self.assertNumQueries(2):
            rates = get_rates_to(self.user, self.euro, date(2025, 11, 1))

        self.assertEqual(rates[self.dollar.pk], Decimal("0.95"))

    def test_the_euro_in_another_currency(self):
        self.rate(self.euro, self.lev, "1.95583", date(2025, 11, 1))

        rates = get_rates_to(self.user, self.lev, date(2025, 11, 1))

        self.assertAlmostEqual(rates[self.euro.pk], Decimal("1.95583"), places=6)

    def test_between_two_other_currencies(self):
        self.rate(self.dollar, self.euro, "0.8", date(2025, 11, 1))
        self.rate(self.lev, self.euro, "0.5", date(2025, 10, 1))

        rates = get_rates_to(self.user, self.lev, date(2025, 11, 1))

        self.assertEqual(
            rates,
            {
                self.lev.pk: Decimal("1"),
                self.euro.pk: Decimal("2"),
                self.dollar.pk: Decimal("1.6"),
            },
        )

    def test_currencies_without_a_rate_are_missing(self):
        self.rate(self.lev, self.euro, "0.5", date(2025, 11, 1))

        rates = get_rates_to(self.user, self.euro, date(2025, 11, 1))
        self.assertEqual(set(rates), {self.euro.pk, self.lev.pk})

        # Without one for the base currency, nothing can be converted.
        rates = get_rates_to(self.user, self.dollar, date(2025, 11, 1))
        self.assertEqual(rates, {self.dollar.pk: Decimal("1")})

    def test_everyone_uses_the_same_rates(self):
        self.rate(self.dollar, self.euro, "0.8", date(2025, 11, 1))
        other_user = self.create_user(email="richard.roe@example.com")
        euro = self.create_currency(name="Euro", code="EUR", author=other_user)
        dollar = self.create_currency(name="Dollar", code="usd", author=other_user)

        rates = get_rates_to(other_user, euro, date(2025, 11, 1))

        self.assertEqual(rates[dollar.pk], Decimal("0.8"))

    def test_display_rate_drops_trailing_zeros(self):
        for rate, expected in [
            ("0.500000", "0.5"),
            ("100", "100"),
            ("1.95583", "1.95583"),
        ]:
            with self.subTest(rate):
                exchange_rate = ExchangeRate(rate=Decimal(rate))
                self.assertEqual(exchange_rate.display_rate, expected)

    def test_one_rate_per_currency_and_day(self):
        self.rate(self.dollar, self.euro, "0.90", date(2025, 11, 1))

        with self.assertRaises(IntegrityError), transaction.atomic():
            self.rate(self.dollar, self.euro, "0.91", date(2025, 11, 1))


class RateHistoryTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.dollar = self.create_currency(name="US Dollar", code="USD")
        self.lev = self.create_currency(name="Lev", code="BGN")

    def rate(self, from_currency, to_currency, rate, day):
        return self.create_exchange_rate(from_currency, to_currency, rate, day)

    def test_latest_rate_on_or_before_each_date(self):
        self.rate(self.dollar, self.euro, "0.90", date(2025, 10, 5))
        self.rate(self.dollar, self.euro, "0.95", date(2025, 11, 5))
        self.rate(self.euro, self.lev, "2", date(2025, 11, 20))
        dates = [date(2025, 9, 30), date(2025, 10, 31), date(2025, 11, 30)]

        with self.assertNumQueries(2):
            history = get_rate_history(self.user, self.euro, dates)

        self.assertEqual(
            history,
            {
                date(2025, 9, 30): {self.euro.pk: Decimal("1")},
                date(2025, 10, 31): {
                    self.euro.pk: Decimal("1"),
                    self.dollar.pk: Decimal("0.90"),
                },
                date(2025, 11, 30): {
                    self.euro.pk: Decimal("1"),
                    self.dollar.pk: Decimal("0.95"),
                    self.lev.pk: Decimal("0.5"),
                },
            },
        )

    def test_agrees_with_get_rates_to(self):
        self.rate(self.dollar, self.euro, "0.90", date(2025, 10, 5))
        self.rate(self.lev, self.euro, "0.51", date(2025, 11, 1))
        day = date(2025, 11, 30)

        self.assertEqual(
            get_rate_history(self.user, self.euro, [day])[day],
            get_rates_to(self.user, self.euro, day),
        )

    def test_before_the_first_rate(self):
        self.rate(self.dollar, self.euro, "0.95", date(2025, 11, 5))
        self.rate(self.dollar, self.euro, "0.97", date(2025, 11, 20))
        dates = [date(2025, 9, 30), date(2025, 11, 30)]

        history = get_rate_history(self.user, self.euro, dates, before_first_rate=True)

        self.assertEqual(history[date(2025, 9, 30)][self.dollar.pk], Decimal("0.95"))
        self.assertEqual(history[date(2025, 11, 30)][self.dollar.pk], Decimal("0.97"))
