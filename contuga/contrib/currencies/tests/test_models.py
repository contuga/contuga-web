from decimal import Decimal

from django.test import TestCase

from contuga.mixins import TestMixin

from ..models import ExchangeRate


class CurrencyModelTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()

    def test_representation_is_the_code(self):
        self.assertEqual(self.currency.representation, "BGN")

    def test_representation_falls_back_to_the_name(self):
        currency = self.create_currency(name="Bitcoin", code="")

        self.assertEqual(currency.representation, "Bitcoin")


class ExchangeRateModelTestCase(TestCase, TestMixin):
    def test_str_shows_the_rate_without_trailing_zeros(self):
        rate = ExchangeRate(code="USD", rate=Decimal("0.92000000000000"))

        self.assertEqual(str(rate), "1 USD = 0.92 EUR")
