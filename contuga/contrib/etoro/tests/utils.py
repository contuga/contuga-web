from decimal import Decimal
from unittest import mock

from contuga.contrib.investments import constants as investment_constants
from contuga.contrib.investments.models import Portfolio

from .. import services
from ..client import PAGE_SIZE
from ..models import Connection

NAMES = {1001: ("ACME", "Acme Inc"), 1002: ("GLOBX", "Globex")}


def position(
    position_id=9001,
    instrument_id=1001,
    units="2",
    amount="100",
    pnl="20",
    opened="2026-11-02T14:30:00.12Z",
    **extra,
):
    """An open position as the pnl endpoint reports it."""
    return {
        "positionID": position_id,
        "instrumentID": instrument_id,
        "openDateTime": opened,
        "openRate": Decimal(amount) / Decimal(units),
        "isBuy": True,
        "leverage": 1,
        "amount": Decimal(amount),
        "units": Decimal(units),
        "initialUnits": Decimal(units),
        "initialAmountInDollars": Decimal(amount),
        "totalFees": Decimal("0"),
        "unrealizedPnL": {"pnL": Decimal(pnl), "closeRate": Decimal("60")},
        **extra,
    }


def closed(
    position_id=8001,
    instrument_id=1001,
    units="2",
    investment="100",
    profit="30",
    fees="0",
    opened="2026-10-01T10:00:00Z",
    closed_at="2026-11-20T15:00:00.5Z",
    **extra,
):
    """A closed position as the trade history reports it."""
    return {
        "positionId": position_id,
        "instrumentId": instrument_id,
        "isBuy": True,
        "leverage": 1,
        "openRate": Decimal(investment) / Decimal(units),
        "openTimestamp": opened,
        "closeRate": (Decimal(investment) + Decimal(profit)) / Decimal(units),
        "closeTimestamp": closed_at,
        "investment": Decimal(investment),
        "initialInvestment": Decimal(investment),
        "netProfit": Decimal(profit),
        "fees": Decimal(fees),
        "units": Decimal(units),
        "parentPositionId": 0,
        **extra,
    }


def snapshot(day, total="150", cash="50", invested="100", pnl="0"):
    return {
        "date": day,
        "totalCash": Decimal(cash),
        "totalInvestedAmount": Decimal(invested),
        "totalPnl": Decimal(pnl),
        "totalBalance": Decimal(total),
    }


class FakeEtoro:
    """Serves the given positions, and the history in pages."""

    def __init__(
        self, positions=(), history=(), snapshots=(), credit="50", page_size=PAGE_SIZE
    ):
        self.positions = list(positions)
        self.mirrors = []
        self.history_items = list(history)
        self.snapshots = list(snapshots)
        self.credit = Decimal(credit)
        self.page_size = page_size
        self.names = dict(NAMES)
        self.requests = []
        self.error = None
        self.balances_error = None

    def account(self):
        return "4242"

    def portfolio(self):
        self.check(("portfolio",))
        return {
            "positions": self.positions,
            "mirrors": self.mirrors,
            "credit": self.credit,
            "unrealizedPnL": sum(
                (item["unrealizedPnL"]["pnL"] for item in self.positions),
                Decimal(0),
            ),
            "accountCurrencyId": 1,
        }, 0

    def history(self, min_date, page):
        self.check(("history", min_date, page))
        items = [
            item for item in self.history_items if item["closeTimestamp"] >= min_date
        ]
        start = (page - 1) * self.page_size
        return items[start : start + self.page_size], 0

    def balances(self, from_date, to_date):
        self.check(("balances", from_date, to_date))
        if self.balances_error:
            raise self.balances_error
        return list(self.snapshots), 0

    def instruments(self, ids):
        self.check(("instruments", tuple(ids)))
        return {pk: self.names[pk] for pk in ids if pk in self.names}

    def check(self, request):
        if self.error:
            raise self.error
        self.requests.append(request)


class EtoroMixin:
    def use(self, fake):
        patcher = mock.patch.object(Connection, "client", lambda connection: fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake

    def create_connection(self, user=None):
        user = user or self.user
        connection = Connection(
            user=user,
            external_id="4242",
            portfolio=Portfolio.objects.create(
                owner=user,
                name="eToro",
                provider=investment_constants.ETORO,
            ),
        )
        connection.set_keys("api-key", "user-key")
        connection.save()
        return connection

    def sync(self, connection):
        services.start(connection)
        for _step in range(100):
            if not connection.queue:
                break
            services.step(connection)
            connection.refresh_from_db()
        services.finish(connection)
