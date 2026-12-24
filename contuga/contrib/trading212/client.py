"""A read-only client for Trading 212's public API, one request per call."""

import base64
import json
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from django.utils.translation import gettext as _

URL = "https://live.trading212.com/api/v0/equity/"
TIMEOUT = 20
PAGE_SIZE = 50
DEFAULT_WAIT = 30
MAX_WAIT = 120


class Trading212Error(Exception):
    pass


class InvalidCredentials(Trading212Error):
    pass


class RateLimited(Trading212Error):
    def __init__(self, message, wait):
        super().__init__(message)
        self.wait = wait


@dataclass
class Page:
    items: list = field(default_factory=list)
    # The query string of the next, older page. Empty on the last one.
    next_query: str = ""
    # Seconds until another request is allowed.
    wait: int = 0


class Client:
    def __init__(self, key_id, secret):
        token = base64.b64encode(f"{key_id}:{secret}".encode()).decode("ascii")
        self.authorization = f"Basic {token}"

    def account(self):
        """The account's id and main currency."""
        data, _wait = self.get("account/info")
        try:
            return str(data["id"]), str(data["currencyCode"])
        except (KeyError, TypeError) as error:
            raise unexpected_answer() from error

    def cash(self):
        data, _wait = self.get("account/cash")
        try:
            return {
                name: Decimal(str(data[name]))
                for name in ("total", "free", "invested", "ppl")
            }
        except (KeyError, TypeError, InvalidOperation) as error:
            raise unexpected_answer() from error

    def portfolio(self):
        """What the account holds now: a list of positions."""
        data, wait = self.get("portfolio")
        if not isinstance(data, list):
            raise unexpected_answer()
        return Page(data, "", wait)

    def history(self, kind, query=""):
        """A page of "transactions", "dividends" or "orders", the newest
        first."""
        data, wait = self.get(f"history/{kind}?{query or f'limit={PAGE_SIZE}'}")
        try:
            # Only the query is used, so the key is always sent to the same
            # address.
            next_query = urlsplit(data.get("nextPagePath") or "").query
            return Page(list(data["items"]), next_query, wait)
        except (AttributeError, KeyError, TypeError) as error:
            raise unexpected_answer() from error

    def get(self, path):
        request = Request(URL + path, headers={"User-Agent": "contuga"})
        # Unredirected, so a redirect can't pass the key on.
        request.add_unredirected_header("Authorization", self.authorization)
        try:
            # Always the https Trading 212 URL above.
            with urlopen(request, timeout=TIMEOUT) as response:  # nosec B310
                data = json.loads(response.read(), parse_float=Decimal)
                return data, wait_for(response.headers)
        except HTTPError as error:
            raise explain(error) from error
        except OSError as error:
            raise Trading212Error(_("Trading 212 can't be reached.")) from error
        except ValueError as error:
            raise unexpected_answer() from error


def wait_for(headers):
    if headers.get("x-ratelimit-remaining") != "0":
        return 0
    return seconds_until_reset(headers)


def seconds_until_reset(headers):
    try:
        wait = int(headers.get("x-ratelimit-reset")) - int(time.time()) + 1
    except (TypeError, ValueError):
        return DEFAULT_WAIT
    return min(max(wait, 1), MAX_WAIT)


def explain(error):
    if error.code == 401:
        return InvalidCredentials(_("Trading 212 didn't accept the API key."))
    if error.code == 403:
        return InvalidCredentials(
            _(
                "The API key isn't allowed to read this. Turn on account data, "
                "portfolio, history, orders, dividends and transactions for it "
                "in Trading 212."
            )
        )
    if error.code == 429:
        return RateLimited(
            _("Trading 212 received too many requests. Please try again in a minute."),
            seconds_until_reset(error.headers),
        )
    return Trading212Error(
        _("Trading 212 answered with an error (%(code)d).") % {"code": error.code}
    )


def unexpected_answer():
    return Trading212Error(_("Trading 212 sent an unexpected answer."))
