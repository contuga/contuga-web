from datetime import date
from decimal import Decimal

from django.test import TestCase

from contuga.contrib.investments import constants
from contuga.contrib.investments.models import Instrument, Portfolio
from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.contrib.transactions.models import Transaction
from contuga.mixins import TestMixin

from .. import services
from ..client import Trading212Error
from .utils import (
    FakeTrading212,
    Trading212Mixin,
    dividend,
    instrument,
    item,
    order,
    position,
)

BOND = instrument("BOND_EQ", "Bond fund", "EUR", "IE0000000002")


class InvestmentsSyncTestCase(TestCase, TestMixin, Trading212Mixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.dollar = self.create_currency(name="Dollar", code="USD")
        self.account = self.create_account(name="Broker EUR")
        self.dollars = self.create_account(name="Broker USD", currency=self.dollar)
        self.connection = self.create_connection()
        self.portfolio = self.connection.portfolio

    def sync(self):
        services.start(self.connection)
        for _step in range(100):
            if not self.connection.queue:
                break
            services.step(self.connection)
            self.connection.refresh_from_db()
        services.finish(self.connection)

    def link(self, **accounts):
        services.link_accounts(self.connection, accounts)
        services.finish(self.connection)

    def trades(self):
        return {
            trade.reference: trade
            for trade in self.portfolio.trades.select_related("instrument")
        }


class TradesTestCase(InvestmentsSyncTestCase):
    def test_reads_every_fill_and_skips_cancelled_orders(self):
        self.use(
            FakeTrading212(
                orders=[
                    order("f4", "120.50", side="SELL", realised="20.50"),
                    order(None, "0"),
                    order("f2", "50.00", held=BOND, quantity="0.5", price="100"),
                    order("f1", "100.00", currency="USD", fee="0.15"),
                ]
            )
        )

        self.sync()

        trades = self.trades()
        self.assertEqual(set(trades), {"f1", "f2", "f4"})
        sale = trades["f4"]
        self.assertEqual(sale.side, constants.SELL)
        self.assertEqual(sale.quantity, Decimal("2"))
        self.assertEqual(sale.value, Decimal("120.50"))
        self.assertEqual(sale.realised, Decimal("20.50"))
        self.assertEqual(sale.instrument.name, "Acme")
        self.assertEqual(sale.instrument.isin, "US0000000001")
        self.assertEqual(sale.instrument.currency_code, "USD")
        self.assertEqual(trades["f1"].currency_code, "USD")
        self.assertEqual(trades["f1"].fees, Decimal("0.15"))
        self.assertIsNone(trades["f1"].realised)
        self.assertEqual(trades["f2"].instrument.name, "Bond fund")
        self.assertEqual(Instrument.objects.filter(owner=self.user).count(), 2)

    def test_the_next_sync_stops_at_known_trades(self):
        fake = self.use(
            FakeTrading212(orders=[order(f"f{n}", "10") for n in range(7, 0, -1)])
        )
        self.sync()
        fake.requests.clear()
        fake.lists["orders"].insert(0, order("f8", "10"))

        self.sync()

        self.assertEqual(len(self.trades()), 8)
        # The first page has the new trade; the second only known ones.
        kinds = [kind for kind, _query in fake.requests]
        self.assertEqual(kinds.count("orders"), 2)

    def test_pages_of_cancelled_orders_dont_stop_the_sync(self):
        self.use(
            FakeTrading212(
                orders=[order(None, "0"), order(None, "0"), order("f1", "10")]
            )
        )

        self.sync()

        self.assertEqual(set(self.trades()), {"f1"})

    def test_an_unexpected_order_is_an_error(self):
        broken = order("f1", "10")
        del broken["fill"]["walletImpact"]
        self.use(FakeTrading212(orders=[broken]))
        services.start(self.connection)

        with self.assertRaises(Trading212Error):
            services.step(self.connection)

    def test_instruments_follow_the_broker_and_keep_the_users_sector(self):
        fake = self.use(FakeTrading212(orders=[order("f1", "10")]))
        self.sync()
        acme = Instrument.objects.get(ticker="ACME_US_EQ")
        acme.sector = constants.INFORMATION_TECHNOLOGY
        acme.save()
        fake.lists["orders"].insert(
            0, order("f2", "10", held=instrument(name="Acme Corp"))
        )

        self.sync()

        acme.refresh_from_db()
        self.assertEqual(acme.name, "Acme Corp")
        self.assertEqual(acme.sector, constants.INFORMATION_TECHNOLOGY)

    def test_instruments_belong_to_their_owner(self):
        other = self.create_user(email="jane@example.com")
        Instrument.objects.create(
            owner=other, ticker="ACME_US_EQ", name="Theirs", currency_code="USD"
        )
        self.use(FakeTrading212(orders=[order("f1", "10")]))

        self.sync()

        self.assertEqual(self.trades()["f1"].instrument.owner, self.user)
        self.assertEqual(Instrument.objects.get(owner=other).name, "Theirs")


class BookingTestCase(InvestmentsSyncTestCase):
    def setUp(self):
        super().setUp()
        self.fake = self.use(
            FakeTrading212(
                [item("t1", "500")],
                orders=[
                    order("f3", "60.00", side="SELL", when="2026-11-13"),
                    order("f2", "100.00", currency="USD"),
                    order("f1", "200.00", when="2026-11-11"),
                ],
            )
        )

    def test_trades_wait_for_an_account(self):
        self.sync()

        self.assertFalse(Transaction.objects.exists())
        self.assertEqual(services.currencies(self.connection), {"EUR": 3, "USD": 1})

    def test_trades_are_booked_in_the_account_of_their_currency(self):
        self.sync()
        self.link(EUR=self.account)

        trades = self.trades()
        buy, sale = trades["f1"].transaction, trades["f3"].transaction
        self.assertEqual(buy.account, self.account)
        self.assertEqual(buy.type, EXPENDITURE)
        self.assertEqual(buy.amount, Decimal("200.00"))
        self.assertEqual(buy.date, date(2026, 11, 11))
        self.assertEqual(buy.description, "Bought: Acme")
        self.assertIsNone(buy.category)
        self.assertEqual(sale.type, INCOME)
        self.assertEqual(sale.description, "Sold: Acme")
        self.assertIsNone(trades["f2"].transaction)
        # The deposit waits in a draft import; the trades are booked.
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("-140.00"))
        self.assertEqual(services.currencies(self.connection), {"EUR": 1, "USD": 1})

    def test_linked_accounts_become_investment_accounts(self):
        self.sync()
        self.link(EUR=self.account, USD=self.dollars)
        self.account.refresh_from_db()
        self.assertEqual(self.account.portfolio, self.portfolio)
        self.assertTrue(self.account.is_investment)
        self.dollars.refresh_from_db()
        self.assertEqual(self.trades()["f2"].transaction.account, self.dollars)

        self.link(EUR=self.account)

        self.dollars.refresh_from_db()
        self.assertFalse(self.dollars.is_investment)

    def test_trades_are_booked_once(self):
        self.sync()
        self.link(EUR=self.account)
        self.sync()
        self.link(EUR=self.account)

        self.assertEqual(Transaction.objects.filter(trade__isnull=False).count(), 2)

    def test_a_deleted_trade_transaction_stays_deleted(self):
        self.sync()
        self.link(EUR=self.account)
        self.trades()["f1"].transaction.delete()

        self.sync()

        self.assertIsNone(self.trades()["f1"].transaction)
        self.assertEqual(Transaction.objects.filter(trade__isnull=False).count(), 1)

    def test_reconnecting_links_the_trades_booked_before(self):
        self.sync()
        self.link(EUR=self.account)
        services.disconnect(self.connection)
        self.assertEqual(Transaction.objects.count(), 2)
        self.account.refresh_from_db()
        self.assertFalse(self.account.is_investment)

        self.connection = self.create_connection()
        self.portfolio = self.connection.portfolio
        self.sync()
        self.link(EUR=self.account)

        self.assertEqual(Transaction.objects.count(), 2)
        self.assertEqual(self.trades()["f1"].transaction.amount, Decimal("200.00"))


class HoldingsTestCase(InvestmentsSyncTestCase):
    def test_unexpected_holdings_are_an_error(self):
        broken = position()
        del broken["currentPrice"]
        self.use(FakeTrading212(positions=[broken]))

        with self.assertRaises(Trading212Error):
            self.sync()

    def test_value_and_holdings(self):
        fake = self.use(
            FakeTrading212(
                orders=[order("f1", "100.00")],
                positions=[
                    position(),
                    position("GIFT_EQ", quantity="1", average="0", current="5"),
                ],
            )
        )

        self.sync()

        self.portfolio.refresh_from_db()
        self.assertEqual(self.portfolio.total, Decimal("1200.50"))
        self.assertEqual(self.portfolio.cash, Decimal("200.50"))
        self.assertEqual(self.portfolio.invested, Decimal("950"))
        self.assertEqual(self.portfolio.unrealised, Decimal("50"))
        self.assertIsNotNone(self.portfolio.synced_at)
        holdings = {
            holding.instrument.ticker: holding
            for holding in self.portfolio.holdings.select_related("instrument")
        }
        acme = holdings["ACME_US_EQ"]
        self.assertEqual(acme.instrument.name, "Acme")
        self.assertEqual(acme.value, Decimal("120"))
        self.assertEqual(acme.cost, Decimal("100"))
        self.assertEqual(acme.unrealised, Decimal("18"))
        # Never traded through the API: named by its ticker.
        self.assertEqual(holdings["GIFT_EQ"].instrument.name, "GIFT_EQ")

        fake.positions = [position(quantity="1")]
        self.sync()

        self.assertEqual(
            list(self.portfolio.holdings.values_list("quantity", flat=True)),
            [Decimal("1")],
        )

    def test_one_snapshot_a_day(self):
        self.use(FakeTrading212())

        self.sync()
        self.sync()

        snapshot = self.portfolio.snapshots.get()
        self.assertEqual(snapshot.total, Decimal("1200.50"))


class PaymentsTestCase(InvestmentsSyncTestCase):
    def test_dividends_and_interest(self):
        self.use(
            FakeTrading212(
                [
                    item("i1", "0.38", type="INTEREST_ON_FREE_CASH"),
                    item("t1", "500"),
                    item("fee", "-1", type="FEE"),
                ],
                [dividend("d2", "1.20", name="Only dividends"), dividend("d1", "2.50")],
                orders=[order("f1", "100")],
            )
        )

        self.sync()
        self.sync()

        payments = {
            payment.reference: payment
            for payment in self.portfolio.payments.select_related("instrument")
        }
        self.assertEqual(set(payments), {"i1", "d1", "d2"})
        self.assertEqual(payments["d1"].kind, constants.DIVIDEND)
        self.assertEqual(payments["d1"].amount, Decimal("2.50"))
        self.assertEqual(payments["d1"].instrument, self.trades()["f1"].instrument)
        self.assertEqual(payments["d2"].instrument.name, "Only dividends")
        self.assertEqual(payments["i1"].kind, constants.INTEREST)
        self.assertIsNone(payments["i1"].instrument)
        self.assertIsNone(payments["d1"].withheld_tax)


class ConnectTestCase(TestCase, TestMixin):
    def test_connecting_makes_a_portfolio_in_the_main_currency(self):
        self.user = self.create_user()

        class Client:
            def __init__(self, *args):
                pass

            def account(self):
                return "7", "GBP"

        from unittest import mock

        with mock.patch.object(services, "Client", Client):
            connection = services.connect(self.user, "key", "secret")
            again = services.connect(self.user, "key", "secret")

        self.assertEqual(Portfolio.objects.get(), connection.portfolio)
        self.assertEqual(again.portfolio, connection.portfolio)
        self.assertEqual(connection.portfolio.provider, constants.TRADING212)
        self.assertEqual(connection.portfolio.currency.code, "GBP")
        self.assertEqual(connection.portfolio.owner, self.user)
