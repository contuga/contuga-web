from decimal import Decimal
from unittest import mock

from contuga.contrib.investments import constants as investment_constants
from contuga.contrib.investments.models import Portfolio

from ..client import Page
from ..models import Connection

CASH = {
    "total": Decimal("1200.50"),
    "free": Decimal("200.50"),
    "invested": Decimal("950"),
    "ppl": Decimal("50"),
}


def item(reference, amount, type="DEPOSIT", currency="EUR", when="2026-11-10"):
    return {
        "type": type,
        "amount": Decimal(amount),
        "currency": currency,
        "reference": reference,
        "dateTime": f"{when}T10:00:00.000Z",
    }


def dividend(reference, amount, name="Acme", when="2026-11-12"):
    return {
        "type": "DIVIDEND",
        "amount": Decimal(amount),
        "currency": "EUR",
        "reference": reference,
        "paidOn": f"{when}T10:00:00.000+02:00",
        "instrument": {"name": name, "ticker": "ACME"},
    }


def instrument(ticker="ACME_US_EQ", name="Acme", currency="USD", isin="US0000000001"):
    return {"ticker": ticker, "name": name, "isin": isin, "currency": currency}


def order(
    fill_id,
    value,
    side="BUY",
    quantity="2",
    price="50",
    currency="EUR",
    when="2026-11-11",
    realised=None,
    fee=None,
    held=None,
):
    """An order with one fill, or a cancelled one if fill_id is None."""
    held = held or instrument()
    result = {
        "order": {
            "id": f"o-{fill_id}",
            "side": side,
            "status": "FILLED" if fill_id else "CANCELLED",
            "ticker": held["ticker"],
            "instrument": held,
        }
    }
    if fill_id is None:
        return result
    wallet = {"currency": currency, "netValue": Decimal(value), "taxes": []}
    if realised is not None:
        wallet["realisedProfitLoss"] = Decimal(realised)
    if fee is not None:
        wallet["taxes"] = [
            {"name": "CURRENCY_CONVERSION_FEE", "quantity": Decimal(f"-{fee}")}
        ]
    result["fill"] = {
        "id": fill_id,
        "quantity": Decimal(quantity if side == "BUY" else f"-{quantity}"),
        "price": Decimal(price),
        "type": "TRADE",
        "filledAt": f"{when}T15:30:00.000Z",
        "walletImpact": wallet,
    }
    return result


def position(ticker="ACME_US_EQ", quantity="2", average="50", current="60", ppl="18"):
    return {
        "ticker": ticker,
        "quantity": Decimal(quantity),
        "averagePrice": Decimal(average),
        "currentPrice": Decimal(current),
        "ppl": Decimal(ppl),
    }


class FakeTrading212:
    """Serves the given lists, newest first, in pages."""

    def __init__(
        self, transactions=(), dividends=(), page_size=2, orders=(), positions=()
    ):
        self.lists = {
            "transactions": list(transactions),
            "dividends": list(dividends),
            "orders": list(orders),
        }
        self.positions = list(positions)
        self.page_size = page_size
        self.requests = []
        self.error = None

    def account(self):
        return "7", "EUR"

    def cash(self):
        if self.error:
            raise self.error
        self.requests.append(("cash", ""))
        return CASH

    def portfolio(self):
        if self.error:
            raise self.error
        self.requests.append(("portfolio", ""))
        return Page(list(self.positions))

    def history(self, kind, query=""):
        if self.error:
            raise self.error
        self.requests.append((kind, query))
        items = self.lists[kind]
        # Like a real cursor, stays in place when newer items arrive.
        left = int(query or len(items))
        start = len(items) - left
        rest = left - self.page_size
        return Page(
            items[start : start + self.page_size], str(rest) if rest > 0 else ""
        )


class Trading212Mixin:
    def use(self, fake):
        patcher = mock.patch.object(Connection, "client", lambda connection: fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake

    def create_connection(self, user=None):
        user = user or self.user
        connection = Connection(
            user=user,
            external_id="7",
            currency_code="EUR",
            portfolio=Portfolio.objects.create(
                owner=user,
                name="Trading 212",
                provider=investment_constants.TRADING212,
            ),
        )
        connection.set_keys("key-id", "very-secret")
        connection.save()
        return connection
