"""A read-only client for eToro's public API, one request per call."""

import json
import uuid
from decimal import Decimal
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.utils.translation import gettext as _

URL = "https://public-api.etoro.com/api/"
TIMEOUT = 30
# The history counts rows before it filters them, so a page can come back
# short, or even empty, before the end. Large pages make that unlikely.
PAGE_SIZE = 200
DEFAULT_WAIT = 60
MAX_WAIT = 120


class EtoroError(Exception):
    pass


class InvalidCredentials(EtoroError):
    pass


class Forbidden(InvalidCredentials):
    pass


class RateLimited(EtoroError):
    def __init__(self, message, wait):
        super().__init__(message)
        self.wait = wait


class Client:
    def __init__(self, api_key, user_key):
        self.api_key = api_key
        self.user_key = user_key

    def account(self):
        """The real account's id."""
        data, _wait = self.get("v1/me")
        try:
            return str(data["realCid"])
        except (KeyError, TypeError) as error:
            raise unexpected_answer() from error

    def portfolio(self):
        """Open positions, cash and unrealised profit, in USD."""
        data, wait = self.get("v1/trading/info/real/pnl")
        try:
            return data["clientPortfolio"], wait
        except (KeyError, TypeError) as error:
            raise unexpected_answer() from error

    def history(self, min_date, page):
        """A page of positions closed since min_date."""
        data, wait = self.get(
            "v1/trading/info/trade/history",
            minDate=min_date,
            page=page,
            pageSize=PAGE_SIZE,
        )
        if not isinstance(data, list):
            raise unexpected_answer()
        return data, wait

    def balances(self, from_date, to_date):
        """The trading account's value at the end of each day."""
        data, wait = self.get(
            "v1/balances/history",
            fromDate=from_date,
            toDate=to_date,
            accountTypes="Trading",
            displayCurrency="USD",
        )
        try:
            return list(data["snapshots"]), wait
        except (KeyError, TypeError) as error:
            raise unexpected_answer() from error

    def instruments(self, ids):
        """{instrument id: (symbol, name)}"""
        data, _wait = self.get(
            "v2/market-data/instruments",
            instrumentsIds=",".join(str(pk) for pk in ids),
            pageSize=len(ids),
        )
        try:
            return {
                int(item["instrumentId"]): (item["symbol"], item.get("displayName"))
                for item in data["results"]
            }
        except (KeyError, TypeError, ValueError) as error:
            raise unexpected_answer() from error

    def get(self, path, **query):
        url = URL + path + (f"?{urlencode(query)}" if query else "")
        request = Request(url, headers={"User-Agent": "contuga"})
        # Unredirected, so a redirect can't pass the keys on.
        request.add_unredirected_header("x-api-key", self.api_key)
        request.add_unredirected_header("x-user-key", self.user_key)
        request.add_header("x-request-id", str(uuid.uuid4()))
        try:
            # Always the https eToro URL above.
            with urlopen(request, timeout=TIMEOUT) as response:  # nosec B310
                data = json.loads(response.read(), parse_float=Decimal)
                return data, wait_for(response.headers)
        except HTTPError as error:
            raise explain(error) from error
        except OSError as error:
            raise EtoroError(_("eToro can't be reached.")) from error
        except ValueError as error:
            raise unexpected_answer() from error


def wait_for(headers):
    if headers.get("RateLimit-Remaining") != "0":
        return 0
    return seconds(headers.get("RateLimit-Reset"))


def seconds(value):
    try:
        wait = int(value)
    except (TypeError, ValueError):
        return DEFAULT_WAIT
    return min(max(wait, 1), MAX_WAIT)


def explain(error):
    if error.code == 401:
        return InvalidCredentials(_("eToro didn't accept the keys."))
    if error.code == 403:
        return Forbidden(
            _(
                "The key isn't allowed to read this. Create a key with read "
                "access in eToro."
            )
        )
    if error.code == 429:
        return RateLimited(
            _("eToro received too many requests. Please try again in a minute."),
            seconds(error.headers.get("Retry-After")),
        )
    return EtoroError(
        _("eToro answered with an error (%(code)d).") % {"code": error.code}
    )


def unexpected_answer():
    return EtoroError(_("eToro sent an unexpected answer."))
