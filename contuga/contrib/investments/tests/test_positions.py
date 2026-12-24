from datetime import date
from decimal import Decimal

from django.test import TestCase

from contuga.mixins import TestMixin

from .. import constants, positions
from ..models import Trade
from .utils import InvestmentsMixin


class ReplayTestCase(TestCase, TestMixin, InvestmentsMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.portfolio = self.create_portfolio()
        self.acme = self.create_instrument()

    def buy(self, value, quantity, day, **kwargs):
        return self.create_trade(
            value=value, quantity=quantity, when=date(2025, 1, day), **kwargs
        )

    def sell(self, value, quantity, day, **kwargs):
        return self.create_trade(
            value=value,
            quantity=quantity,
            when=date(2025, 1, day),
            side=constants.SELL,
            **kwargs,
        )

    def replay(self):
        return positions.replay(Trade.objects.all())

    def test_average_cost(self):
        self.buy("100", "10", 1)
        self.buy("200", "10", 2)
        sale = self.sell("90", "5", 3)

        position = self.replay()[self.portfolio.pk, self.acme.pk]

        # 300 for 20 is 15 each: 5 cost 75.
        self.assertEqual(position.realised, {sale.pk: Decimal("15.00")})
        self.assertEqual(position.quantity, Decimal("15"))
        self.assertEqual(position.cost, Decimal("225"))
        self.assertEqual(position.average_price, Decimal("15"))

    def test_order_comes_from_the_dates(self):
        sale = self.sell("90", "5", 3)
        self.buy("200", "10", 2)
        self.buy("100", "10", 1)

        self.assertEqual(
            positions.realised(Trade.objects.all()), {sale.pk: Decimal("15.00")}
        )

    def test_the_brokers_result_wins(self):
        self.buy("100", "10", 1)
        sale = self.sell("60", "5", 2, realised="9.87")

        self.assertEqual(
            positions.realised(Trade.objects.all()), {sale.pk: Decimal("9.87")}
        )

    def test_a_loss(self):
        self.buy("100", "10", 1)
        sale = self.sell("30", "10", 2)

        position = self.replay()[self.portfolio.pk, self.acme.pk]
        self.assertEqual(position.realised[sale.pk], Decimal("-70.00"))
        self.assertEqual(position.quantity, 0)
        self.assertIsNone(position.average_price)

    def test_selling_more_than_was_bought_is_unknown(self):
        self.buy("100", "10", 1)
        sale = self.sell("200", "15", 2)
        self.buy("50", "5", 3)
        later = self.sell("12", "1", 4)

        result = positions.realised(Trade.objects.all())

        self.assertIsNone(result[sale.pk])
        # Sold out, then a fresh start.
        self.assertEqual(result[later.pk], Decimal("2.00"))

    def test_mixed_currencies_are_unknown_until_sold_out(self):
        self.buy("100", "10", 1)
        self.buy("110", "10", 2, currency_code="USD")
        sale = self.sell("50", "5", 3)

        position = self.replay()[self.portfolio.pk, self.acme.pk]

        self.assertIsNone(position.realised[sale.pk])
        self.assertTrue(position.broken)
        self.assertIsNone(position.average_price)

    def test_instruments_are_kept_apart(self):
        other = self.create_instrument(ticker="OTHER", name="Other")
        self.buy("100", "10", 1)
        self.buy("10", "10", 1, instrument=other)
        sale = self.sell("5", "5", 2, instrument=other)

        result = self.replay()

        self.assertEqual(
            result[self.portfolio.pk, other.pk].realised, {sale.pk: Decimal("0.00")}
        )
        self.assertEqual(
            result[self.portfolio.pk, self.acme.pk].quantity, Decimal("10")
        )

    def test_portfolios_are_kept_apart(self):
        other = self.create_portfolio(name="Other")
        self.buy("100", "10", 1)
        self.buy("10", "10", 1, portfolio=other)
        sale = self.sell("50", "5", 2, portfolio=other)

        self.assertEqual(
            positions.realised(Trade.objects.all()), {sale.pk: Decimal("45.00")}
        )
