from datetime import date
from decimal import Decimal

from django.db.models.functions import TruncMonth
from django.test import TestCase

from contuga.contrib.analytics.utils.conversion import get_converted_totals
from contuga.contrib.currencies.models import ExchangeRate
from contuga.mixins import TestMixin

from ..models import Snapshot
from .utils import InvestmentsMixin


class NetWorthTestCase(TestCase, TestMixin, InvestmentsMixin):
    """Net worth counts what portfolios hold, at market value."""

    def setUp(self):
        self.user = self.create_user()
        self.euro = self.currency = self.create_currency(name="Euro", code="EUR")
        self.dollar = self.create_currency(name="Dollar", code="USD")
        self.user.settings.base_currency = self.euro
        self.user.settings.save()
        self.account = self.create_account(name="Bank")
        self.create_income(amount=Decimal("1000"), date=date(2025, 1, 10))

    def snapshot(self, portfolio, day, total, cash):
        Snapshot.objects.create(
            portfolio=portfolio,
            date=day,
            total=Decimal(total),
            cash=Decimal(cash),
            invested=0,
            unrealised=0,
        )

    def history(self):
        # As the dashboard asks for it: also when all is in one currency.
        converted = get_converted_totals(
            self.user,
            [],
            [date(2025, month, 1) for month in range(1, 5)],
            date(2025, 4, 30),
            TruncMonth,
            only_with_other_currencies=False,
        )
        return [point["amount"] for point in converted["net_worth_history"]]

    def test_holdings_from_the_last_snapshot_of_each_period(self):
        portfolio = self.create_portfolio()
        # Cash is in the investment accounts already: only the rest counts.
        self.snapshot(portfolio, date(2025, 2, 3), "500", "100")
        self.snapshot(portfolio, date(2025, 2, 27), "600", "100")
        self.snapshot(portfolio, date(2025, 4, 2), "700", "50")

        self.assertEqual(
            self.history(),
            [Decimal("1000"), Decimal("1500"), Decimal("1500"), Decimal("1650")],
        )

    def test_converted_from_the_portfolios_currency(self):
        self.currency = self.dollar
        portfolio = self.create_portfolio()
        ExchangeRate.objects.create(
            author=self.user,
            from_currency=self.dollar,
            to_currency=self.euro,
            rate=Decimal("0.5"),
            date=date(2025, 1, 1),
        )
        self.snapshot(portfolio, date(2025, 3, 1), "300", "100")

        self.assertEqual(self.history()[-1], Decimal("1100"))

    def test_someone_elses_portfolio_doesnt_count(self):
        other = self.create_user(email="jane@example.com")
        self.snapshot(self.create_portfolio(owner=other), date(2025, 2, 1), "900", "0")

        self.assertEqual(self.history()[-1], Decimal("1000"))
