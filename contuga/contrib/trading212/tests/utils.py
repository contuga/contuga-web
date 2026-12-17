from decimal import Decimal
from unittest import mock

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


class FakeTrading212:
    """Serves the given lists, newest first, in pages."""

    def __init__(self, transactions=(), dividends=(), page_size=2):
        self.lists = {
            "transactions": list(transactions),
            "dividends": list(dividends),
        }
        self.page_size = page_size
        self.requests = []
        self.error = None

    def account(self):
        return "7", "EUR"

    def cash(self):
        self.requests.append(("cash", ""))
        return CASH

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
        connection = Connection(
            user=user or self.user, external_id="7", currency_code="EUR"
        )
        connection.set_keys("key-id", "very-secret")
        connection.save()
        return connection
