from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from contuga.contrib.investments import constants
from contuga.contrib.investments.models import Instrument, Portfolio, Snapshot
from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.mixins import TestMixin

from .. import services
from ..client import EtoroError, Forbidden, InvalidCredentials
from ..models import Connection
from .utils import EtoroMixin, FakeEtoro, closed, position, snapshot


class SyncTestCase(TestCase, TestMixin, EtoroMixin):
    def setUp(self):
        self.user = self.create_user()
        self.dollar = self.create_currency(name="Dollar", code="USD")
        self.account = self.create_account(name="eToro", currency=self.dollar)
        self.connection = self.create_connection()
        self.portfolio = self.connection.portfolio

    def trades(self):
        return {
            trade.reference: trade
            for trade in self.portfolio.trades.select_related("instrument")
        }


class PositionsTestCase(SyncTestCase):
    def test_open_positions_are_buys_and_holdings(self):
        self.use(
            FakeEtoro(
                positions=[
                    position(9001, units="2", amount="100", pnl="20"),
                    position(9002, units="1", amount="60", pnl="-4"),
                    position(9003, instrument_id=1002, units="10", amount="30"),
                ]
            )
        )

        self.sync(self.connection)

        trades = self.trades()
        self.assertEqual(set(trades), {"open-9001", "open-9002", "open-9003"})
        buy = trades["open-9001"]
        self.assertEqual(buy.side, constants.BUY)
        self.assertEqual(buy.quantity, Decimal("2"))
        self.assertEqual(buy.value, Decimal("100"))
        self.assertEqual(buy.price, Decimal("50"))
        self.assertEqual(buy.currency_code, "USD")
        self.assertEqual(buy.executed_at.date(), date(2026, 11, 2))
        self.assertEqual(buy.instrument.ticker, "ACME")
        self.assertEqual(buy.instrument.name, "Acme Inc")
        self.assertEqual(buy.instrument.currency_code, "USD")

        acme = self.portfolio.holdings.get(instrument__ticker="ACME")
        self.assertEqual(acme.quantity, Decimal("3"))
        cent = Decimal("0.01")
        self.assertEqual(acme.cost.quantize(cent), Decimal("160"))
        self.assertEqual(acme.value.quantize(cent), Decimal("176"))
        self.assertEqual(acme.unrealised, Decimal("16"))
        self.assertEqual(self.portfolio.holdings.count(), 2)

    def test_value_and_todays_snapshot(self):
        fake = self.use(
            FakeEtoro(
                positions=[position(units="2", amount="100", pnl="20")], credit="50"
            )
        )
        fake.mirrors = [
            {
                "mirrorID": 5,
                "availableAmount": Decimal("10"),
                "positions": [position(9100, instrument_id=1002, amount="40", pnl="2")],
            }
        ]

        self.sync(self.connection)

        self.portfolio.refresh_from_db()
        self.assertEqual(self.portfolio.cash, Decimal("60"))
        self.assertEqual(self.portfolio.invested, Decimal("140"))
        self.assertEqual(self.portfolio.unrealised, Decimal("20"))
        self.assertEqual(self.portfolio.total, Decimal("220"))
        today = self.portfolio.snapshots.get(date=timezone.localdate())
        self.assertEqual(today.total, Decimal("220"))
        self.assertIn("open-9100", self.trades())

    def test_instrument_names_are_asked_for_once(self):
        fake = self.use(FakeEtoro(positions=[position()]))

        self.sync(self.connection)
        self.sync(self.connection)

        asked = [request for request in fake.requests if request[0] == "instruments"]
        self.assertEqual(asked, [("instruments", (1001,))])

    def test_an_instrument_eToro_no_longer_knows(self):
        self.use(FakeEtoro(positions=[position(instrument_id=7)]))

        self.sync(self.connection)

        instrument = Instrument.objects.get(owner=self.user)
        self.assertEqual(instrument.ticker, "eToro 7")
        self.assertEqual(instrument.name, "eToro 7")

    def test_a_deleted_instrument_comes_back(self):
        fake = self.use(FakeEtoro(positions=[position()]))
        self.sync(self.connection)
        Instrument.objects.filter(owner=self.user).delete()

        self.sync(self.connection)

        self.assertEqual(self.trades()["open-9001"].instrument.ticker, "ACME")
        asked = [request for request in fake.requests if request[0] == "instruments"]
        self.assertEqual(len(asked), 1)

    def test_instruments_are_shared_with_other_portfolios(self):
        existing = Instrument.objects.create(
            owner=self.user, ticker="ACME", name="Acme", currency_code="USD", sector=45
        )
        self.use(FakeEtoro(positions=[position()]))

        self.sync(self.connection)

        self.assertEqual(self.trades()["open-9001"].instrument, existing)
        self.assertEqual(Instrument.objects.filter(owner=self.user).count(), 1)

    def test_an_unexpected_answer_is_an_error(self):
        broken = position()
        del broken["amount"]
        self.use(FakeEtoro(positions=[broken]))

        with self.assertRaises(EtoroError):
            services.start(self.connection)
            services.step(self.connection)


class HistoryTestCase(SyncTestCase):
    def test_a_closed_position_is_a_buy_and_a_sale(self):
        self.use(FakeEtoro(history=[closed(8001, investment="100", profit="30")]))

        self.sync(self.connection)

        trades = self.trades()
        self.assertEqual(set(trades), {"open-8001", "close-8001-1795186800500"})
        sale = trades["close-8001-1795186800500"]
        self.assertEqual(sale.side, constants.SELL)
        self.assertEqual(sale.quantity, Decimal("2"))
        self.assertEqual(sale.value, Decimal("130"))
        self.assertEqual(sale.price, Decimal("65"))
        self.assertEqual(sale.realised, Decimal("30"))
        self.assertEqual(sale.fees, Decimal("0"))
        self.assertEqual(trades["open-8001"].value, Decimal("100"))
        self.assertEqual(trades["open-8001"].executed_at.date(), date(2026, 10, 1))

    def test_dividends_are_paid_at_the_close(self):
        self.use(FakeEtoro(history=[closed(fees="-4.46")]))

        self.sync(self.connection)

        payment = self.portfolio.payments.get()
        self.assertEqual(payment.kind, constants.DIVIDEND)
        self.assertEqual(payment.amount, Decimal("4.46"))
        self.assertEqual(payment.currency_code, "USD")
        self.assertEqual(payment.instrument.ticker, "ACME")
        self.assertEqual(payment.paid_at.date(), date(2026, 11, 20))
        sale = self.portfolio.trades.get(side=constants.SELL)
        self.assertEqual(sale.value, Decimal("130"))
        self.assertEqual(sale.realised, Decimal("30"))

    def test_overnight_fees_come_off_the_sale(self):
        self.use(FakeEtoro(history=[closed(fees="2.50")]))

        self.sync(self.connection)

        sale = self.portfolio.trades.get(side=constants.SELL)
        self.assertEqual(sale.value, Decimal("127.50"))
        self.assertEqual(sale.realised, Decimal("27.50"))
        self.assertEqual(sale.fees, Decimal("2.50"))
        self.assertFalse(self.portfolio.payments.exists())

    def buys(self):
        return sorted(
            (trade.quantity, trade.value)
            for trade in self.portfolio.trades.filter(side=constants.BUY)
        )

    def partly_closed(self, position_id=8001, closed_at="2026-11-20T15:00:00Z"):
        """One of four units, bought for 200, closed early."""
        return closed(
            position_id,
            units="1",
            investment="50",
            initialInvestment=Decimal("200"),
            closed_at=closed_at,
        )

    def rest_open(self):
        return position(
            8001,
            units="3",
            amount="150",
            initialUnits=Decimal("4"),
            initialAmountInDollars=Decimal("200"),
            unitsBaseValueDollars=Decimal("150"),
            isPartiallyAltered=True,
        )

    def test_a_partial_close_under_the_same_id(self):
        fake = self.use(FakeEtoro(positions=[position(8001, units="4", amount="200")]))
        self.sync(self.connection)
        services.link_account(self.connection, self.account)
        services.finish(self.connection)
        fake.positions = [self.rest_open()]
        fake.history_items = [self.partly_closed()]

        self.sync(self.connection)

        self.assertEqual(
            self.buys(), [(Decimal("1"), Decimal("50")), (Decimal("3"), Decimal("150"))]
        )
        rest = self.trades()["open-8001"]
        self.assertEqual(rest.transaction.amount, Decimal("150"))
        self.account.refresh_from_db()
        # 200 out in two parts, 80 back for the part closed.
        self.assertEqual(self.account.balance, Decimal("-120"))

        fake.positions = []
        fake.history_items.append(
            closed(
                8001,
                units="3",
                investment="150",
                profit="15",
                initialInvestment=Decimal("200"),
                closed_at="2026-12-01T15:00:00Z",
            )
        )
        self.sync(self.connection)

        self.assertEqual(len(self.buys()), 2)
        self.assertEqual(self.portfolio.trades.filter(side=constants.SELL).count(), 2)

    def test_a_partial_close_under_a_new_id(self):
        for initial in ("50", "200"):
            with self.subTest(initial=initial):
                self.portfolio.trades.all().delete()
                part = self.partly_closed(position_id=8500)
                part["initialInvestment"] = Decimal(initial)
                self.use(FakeEtoro(positions=[self.rest_open()], history=[part]))

                self.sync(self.connection)

                self.assertEqual(
                    self.buys(),
                    [(Decimal("1"), Decimal("50")), (Decimal("3"), Decimal("150"))],
                )

    def test_a_position_closed_in_parts_before_the_first_sync(self):
        self.use(
            FakeEtoro(
                history=[
                    self.partly_closed(),
                    closed(
                        8001,
                        units="3",
                        investment="150",
                        initialInvestment=Decimal("200"),
                        closed_at="2026-12-01T15:00:00Z",
                    ),
                ]
            )
        )

        self.sync(self.connection)

        self.assertEqual(
            self.buys(), [(Decimal("1"), Decimal("50")), (Decimal("3"), Decimal("150"))]
        )

    def test_a_position_seen_open_then_closed_is_bought_once(self):
        fake = self.use(FakeEtoro(positions=[position(8001, amount="100")]))
        self.sync(self.connection)
        fake.positions = []
        fake.history_items = [closed(8001, investment="100", profit="10")]

        self.sync(self.connection)

        self.assertEqual(
            sorted(trade.side for trade in self.portfolio.trades.all()),
            [constants.BUY, constants.SELL],
        )
        self.assertFalse(self.portfolio.holdings.exists())

    def test_pages_are_read_until_an_empty_one(self):
        history = [
            closed(8000 + n, closed_at=f"2026-11-{n:02}T10:00:00Z") for n in range(1, 6)
        ]
        fake = self.use(FakeEtoro(history=history, page_size=2))

        self.sync(self.connection)

        pages = [request for request in fake.requests if request[0] == "history"]
        self.assertEqual(
            pages, [("history", "2007-01-01", page) for page in range(1, 5)]
        )
        self.assertEqual(self.portfolio.trades.count(), 10)

    def test_the_next_sync_reads_from_shortly_before_the_last_close(self):
        fake = self.use(FakeEtoro(history=[closed(closed_at="2026-11-20T15:00:00Z")]))
        self.sync(self.connection)
        fake.requests.clear()

        self.sync(self.connection)

        self.assertIn(("history", "2026-11-13", 1), fake.requests)
        self.assertEqual(self.portfolio.trades.count(), 2)

    def test_an_interrupted_sync_goes_on_first(self):
        history = [
            closed(8000 + n, closed_at=f"2026-11-{n:02}T10:00:00Z") for n in range(1, 6)
        ]
        fake = self.use(FakeEtoro(history=history, page_size=2))
        services.start(self.connection)
        services.step(self.connection)
        self.connection.refresh_from_db()
        services.step(self.connection)
        self.connection.refresh_from_db()
        fake.error = EtoroError("down")
        with self.assertRaises(EtoroError):
            services.step(self.connection)
        fake.error = None

        services.start(self.connection)

        self.assertEqual(
            self.connection.queue,
            [
                ["history", "2007-01-01|2"],
                ["positions", ""],
                ["history", "2007-01-01|1"],
                ["balances", ""],
            ],
        )
        self.sync(self.connection)
        self.assertEqual(self.portfolio.trades.count(), 10)


class BalancesTestCase(SyncTestCase):
    def test_the_last_year_of_values(self):
        today = timezone.localdate()
        fake = self.use(
            FakeEtoro(
                snapshots=[
                    snapshot("2026-01-05", total="120", cash="20", invested="90"),
                    snapshot("2026-01-06", total="125", pnl="5"),
                ]
            )
        )

        self.sync(self.connection)

        self.assertIn(
            (
                "balances",
                (today - timedelta(days=364)).isoformat(),
                (today - timedelta(days=1)).isoformat(),
            ),
            fake.requests,
        )
        first = self.portfolio.snapshots.get(date=date(2026, 1, 5))
        self.assertEqual(
            (first.total, first.cash, first.invested, first.unrealised),
            (Decimal("120"), Decimal("20"), Decimal("90"), Decimal("0")),
        )
        self.assertEqual(self.portfolio.snapshots.count(), 3)

    def test_the_end_of_the_day_replaces_what_a_sync_saw(self):
        Snapshot.objects.create(
            portfolio=self.portfolio,
            date=date(2026, 1, 5),
            total=1,
            cash=1,
            invested=0,
            unrealised=0,
        )
        self.use(FakeEtoro(snapshots=[snapshot("2026-01-05", total="120")]))

        self.sync(self.connection)

        self.assertEqual(
            self.portfolio.snapshots.get(date=date(2026, 1, 5)).total,
            Decimal("120"),
        )

    def test_keys_without_access_to_balances_still_sync(self):
        fake = self.use(FakeEtoro(positions=[position()]))
        fake.balances_error = Forbidden("no")

        self.sync(self.connection)

        self.connection.refresh_from_db()
        self.assertIsNotNone(self.connection.last_synced_at)
        self.assertEqual(self.portfolio.snapshots.count(), 1)


class BookingTestCase(SyncTestCase):
    def setUp(self):
        super().setUp()
        self.use(
            FakeEtoro(
                positions=[position(9001, amount="100")],
                history=[closed(8001, investment="200", profit="-20", fees="-3")],
            )
        )
        self.sync(self.connection)

    def test_nothing_is_booked_without_an_account(self):
        self.assertFalse(self.account.transactions.exists())

    def test_trades_and_dividends_are_booked_in_the_account(self):
        services.link_account(self.connection, self.account)
        services.finish(self.connection)

        rows = sorted(
            (transaction.type, transaction.amount)
            for transaction in self.account.transactions.all()
        )
        self.assertEqual(
            rows,
            [
                (EXPENDITURE, Decimal("100")),
                (EXPENDITURE, Decimal("200")),
                (INCOME, Decimal("3")),
                (INCOME, Decimal("180")),
            ],
        )
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("-117"))
        self.assertEqual(list(self.portfolio.accounts.all()), [self.account])

    def test_choosing_no_account_unlinks_it(self):
        services.link_account(self.connection, self.account)

        services.link_account(self.connection, None)

        self.assertFalse(self.portfolio.accounts.exists())

    def test_disconnecting_keeps_the_booked_transactions(self):
        services.link_account(self.connection, self.account)
        services.finish(self.connection)

        services.disconnect(self.connection)

        self.assertFalse(Portfolio.objects.exists())
        self.assertEqual(self.account.transactions.count(), 4)
        self.account.refresh_from_db()
        self.assertIsNone(self.account.portfolio)


class ConnectTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()

    def connect(self, account="4242"):
        client = mock.Mock()
        client.return_value.account.return_value = account
        with mock.patch.object(services, "Client", client):
            return services.connect(self.user, "api", "user")

    def test_connecting_makes_a_dollar_portfolio(self):
        connection = self.connect()
        again = self.connect()

        self.assertEqual(Portfolio.objects.get(), connection.portfolio)
        self.assertEqual(again.portfolio, connection.portfolio)
        self.assertEqual(connection.portfolio.provider, constants.ETORO)
        self.assertEqual(connection.portfolio.name, "eToro")
        self.assertEqual(connection.portfolio.currency.code, "USD")
        self.assertEqual(connection.external_id, "4242")
        self.assertNotIn("api", connection.encrypted_api_key)

    def test_keys_for_another_account_are_refused(self):
        self.connect()

        with self.assertRaises(ValidationError):
            self.connect(account="5555")


class StepTestCase(SyncTestCase):
    def test_nothing_queued_asks_for_nothing(self):
        fake = self.use(FakeEtoro())

        self.assertEqual(services.step(self.connection), 0)

        self.assertEqual(fake.requests, [])

    def test_a_request_another_tab_already_made_is_not_saved_twice(self):
        fake = self.use(FakeEtoro(positions=[position()]))
        services.start(self.connection)
        stale = Connection.objects.get(pk=self.connection.pk)
        services.step(self.connection)

        self.assertEqual(services.step(stale), 0)

        self.assertEqual(self.portfolio.trades.count(), 1)
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.queue[0][0], "history")
        # Both tabs asked; only the first answer was kept.
        self.assertEqual(
            [request[0] for request in fake.requests].count("portfolio"), 2
        )

    def test_unexpected_history_and_balances_are_errors(self):
        broken = closed()
        del broken["netProfit"]
        for fake in (
            FakeEtoro(history=[broken]),
            FakeEtoro(snapshots=[{"date": "2026-01-05"}]),
            FakeEtoro(snapshots=[snapshot("05.01.2026")]),
        ):
            with self.subTest(fake=fake):
                self.use(fake)
                services.start(self.connection)
                with self.assertRaises(EtoroError):
                    for _step in range(3):
                        services.step(self.connection)
                        self.connection.refresh_from_db()

    def test_times_without_a_zone_are_utc(self):
        self.use(FakeEtoro(history=[closed(closed_at="2026-11-20T23:30:00")]))

        self.sync(self.connection)

        sale = self.portfolio.trades.get(side=constants.SELL)
        self.assertEqual(
            sale.executed_at,
            datetime(2026, 11, 20, 23, 30, tzinfo=dt_timezone.utc),
        )

    def test_a_partial_close_before_an_account_is_chosen(self):
        fake = self.use(FakeEtoro(positions=[position(8001, units="4", amount="200")]))
        self.sync(self.connection)
        fake.positions = [
            position(
                8001, units="3", amount="150", unitsBaseValueDollars=Decimal("150")
            )
        ]

        self.sync(self.connection)

        rest = self.trades()["open-8001"]
        self.assertEqual((rest.quantity, rest.value), (Decimal("3"), Decimal("150")))
        self.assertIsNone(rest.transaction)

        services.link_account(self.connection, self.account)
        services.finish(self.connection)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("-150"))


class KeysTestCase(SyncTestCase):
    def test_the_client_reads_the_saved_keys(self):
        client = self.connection.client()

        self.assertEqual((client.api_key, client.user_key), ("api-key", "user-key"))

    @override_settings(
        FIELD_ENCRYPTION_KEYS=["w2Yb0pYQf0m3n0oT0Zk3o4Wm3x3yq9m0oFJ0m0o2b3E="]
    )
    def test_unreadable_keys(self):
        connection = self.create_connection(user=self.create_user(email="j@x.com"))
        with override_settings(
            FIELD_ENCRYPTION_KEYS=["zmrVwG0w3yAf8V7Yk3zq2rC0-ox_GSo8Z3qkmGJqkN8="]
        ):
            with self.assertRaises(InvalidCredentials):
                connection.client()
