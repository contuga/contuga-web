from django.test import TestCase

from contuga.mixins import TestMixin

from .. import constants
from .utils import InvestmentsMixin


class StrTestCase(TestCase, TestMixin, InvestmentsMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.portfolio = self.create_portfolio()
        self.acme = self.create_instrument()

    def test_trade(self):
        trade = self.create_trade(
            side=constants.BUY, quantity="2.500", instrument=self.acme
        )

        self.assertEqual(str(trade), f"{trade.get_side_display()} 2.5 {self.acme}")

    def test_payment(self):
        payment = self.create_payment(amount="12.50", kind=constants.DIVIDEND)

        self.assertEqual(str(payment), f"{payment.get_kind_display()} 12.50 EUR")

    def test_holding(self):
        holding = self.create_holding(quantity="3.00", instrument=self.acme)

        self.assertEqual(str(holding), f"3 {self.acme}")
