from datetime import date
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
        self.user = self.create_user()
        euro = self.create_currency(name="Euro", code="EUR")
        lev = self.create_currency()

        rate = ExchangeRate.objects.create(
            author=self.user,
            from_currency=euro,
            to_currency=lev,
            rate=Decimal("1.9558300000"),
            date=date(2026, 12, 8),
        )

        self.assertEqual(str(rate), "1 Euro = 1.95583 Bulgarian lev")
