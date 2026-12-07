from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase

from contuga.mixins import TestMixin

from ..models import ExchangeRate
from ..rates import get_rates_to


class RatesTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.lev = self.create_currency(name="Lev", code="BGN")
        self.dollar = self.create_currency(name="US Dollar", code="USD")

    def rate(self, from_currency, to_currency, rate, day, author=None):
        return ExchangeRate.objects.create(
            author=author or self.user,
            from_currency=from_currency,
            to_currency=to_currency,
            rate=Decimal(rate),
            date=day,
        )

    def test_base_currency_is_worth_one(self):
        self.assertEqual(
            get_rates_to(self.user, self.euro, date(2025, 11, 1)),
            {self.euro.pk: Decimal("1")},
        )

    def test_latest_rate_on_or_before_the_date(self):
        self.rate(self.dollar, self.euro, "0.90", date(2025, 10, 1))
        self.rate(self.dollar, self.euro, "0.95", date(2025, 11, 1))
        self.rate(self.dollar, self.euro, "0.99", date(2025, 11, 2))

        with self.assertNumQueries(1):
            rates = get_rates_to(self.user, self.euro, date(2025, 11, 1))

        self.assertEqual(rates[self.dollar.pk], Decimal("0.95"))

    def test_a_rate_entered_the_other_way_round_is_inverted(self):
        self.rate(self.euro, self.lev, "1.95583", date(2025, 11, 1))

        rates = get_rates_to(self.user, self.euro, date(2025, 11, 1))

        self.assertAlmostEqual(rates[self.lev.pk], Decimal("0.511292"), places=6)

    def test_currencies_without_a_rate_are_missing(self):
        self.rate(self.dollar, self.lev, "1.7", date(2025, 11, 1))
        other_user = self.create_user(email="richard.roe@example.com")
        self.rate(self.lev, self.euro, "0.5", date(2025, 11, 1), author=other_user)

        rates = get_rates_to(self.user, self.euro, date(2025, 11, 1))

        self.assertEqual(set(rates), {self.euro.pk})

    def test_display_rate_drops_trailing_zeros(self):
        for rate, expected in [
            ("0.500000", "0.5"),
            ("100", "100"),
            ("1.95583", "1.95583"),
        ]:
            with self.subTest(rate):
                exchange_rate = ExchangeRate(rate=Decimal(rate))
                self.assertEqual(exchange_rate.display_rate, expected)

    def test_one_rate_per_pair_and_day(self):
        self.rate(self.dollar, self.euro, "0.90", date(2025, 11, 1))

        with self.assertRaises(IntegrityError), transaction.atomic():
            self.rate(self.dollar, self.euro, "0.91", date(2025, 11, 1))

    def test_rate_between_different_currencies(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.rate(self.euro, self.euro, "1", date(2025, 11, 1))
