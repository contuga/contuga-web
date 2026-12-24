from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from contuga.contrib.analytics.utils.overview import generate_overview
from contuga.contrib.categories import rules
from contuga.contrib.categories.models import CategoryRule
from contuga.contrib.imports import services as import_services
from contuga.contrib.transactions.constants import EXPENDITURE
from contuga.mixins import TestMixin

from .. import services
from .utils import InvestmentsMixin


class TradesInReportsTestCase(TestCase, TestMixin, InvestmentsMixin):
    """A trade swaps cash for shares: it is neither income nor spending."""

    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Broker")
        self.portfolio = self.create_portfolio(accounts=[self.account])
        self.buy = self.create_trade(value="300", when=date(2025, 9, 2))
        self.create_trade(value="120", side="sell", when=date(2025, 9, 3))
        services.book_trades(self.portfolio)

    def test_the_overview_leaves_trades_out(self):
        self.create_income(amount=Decimal("1000"), date=date(2025, 9, 1))
        self.create_expenditure(amount=Decimal("250"), date=date(2025, 9, 1))

        result = generate_overview(
            self.user, start_date=date(2025, 9, 1), end_date=date(2025, 9, 30)
        )

        summary = result["currencies"][0]
        self.assertEqual(summary["income"], Decimal("1000"))
        self.assertEqual(summary["expenditures"], Decimal("250"))
        largest = [row["amount"] for row in summary["largest_expenditures"]]
        self.assertEqual(largest, [Decimal("250")])

    def test_but_they_move_the_balance(self):
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("-180"))

    def test_category_rules_dont_touch_trades(self):
        category = self.create_category()
        CategoryRule.objects.create(
            author=self.user, pattern="Bought", category=category
        )

        candidates = rules.candidates(self.user, replace=True)

        self.assertFalse(candidates.filter(trade__isnull=False).exists())

    def test_a_trade_is_never_the_other_half_of_a_transfer(self):
        bank = self.create_account(name="Bank")
        rows = [
            {
                "state": import_services.NEW,
                "type": "income",
                "amount": "300.00",
                "date": "2025-09-02",
                "description": "From the broker",
            }
        ]

        import_services.find_transfers(bank, rows)

        # The buy has the same amount, the opposite type and a near date.
        self.buy.refresh_from_db()
        self.assertEqual(self.buy.transaction.type, EXPENDITURE)
        self.assertNotIn("transfer", rows[0])


class BookingTimeTestCase(TestCase, TestMixin, InvestmentsMixin):
    def test_the_date_is_the_local_day_of_the_trade(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        account = self.create_account()
        portfolio = self.create_portfolio(accounts=[account])
        trade = self.create_trade(
            portfolio=portfolio,
            executed_at=timezone.make_aware(
                timezone.datetime(2025, 9, 2, 23, 30),
                timezone.get_fixed_timezone(-120),
            ),
        )

        services.book_trades(portfolio)

        trade.refresh_from_db()
        self.assertEqual(trade.transaction.date, timezone.localdate(trade.executed_at))
