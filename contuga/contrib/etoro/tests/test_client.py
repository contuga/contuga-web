import io
import json
import uuid
from decimal import Decimal
from email.message import Message
from unittest import mock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from django.test import SimpleTestCase

from ..client import (
    DEFAULT_WAIT,
    MAX_WAIT,
    PAGE_SIZE,
    Client,
    EtoroError,
    Forbidden,
    InvalidCredentials,
    RateLimited,
)


def headers(**values):
    message = Message()
    for name, value in values.items():
        message[name.replace("_", "-")] = str(value)
    return message


def answer(body, **headers_):
    response = mock.MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = (
        body if isinstance(body, bytes) else json.dumps(body).encode()
    )
    response.headers = headers(**headers_)
    return response


def http_error(code, **headers_):
    return HTTPError("https://example.com", code, "", headers(**headers_), io.BytesIO())


class ClientTestCase(SimpleTestCase):
    def setUp(self):
        patcher = mock.patch("contuga.contrib.etoro.client.urlopen")
        self.urlopen = patcher.start()
        self.addCleanup(patcher.stop)
        self.etoro = Client("api-key", "user-key")

    def request(self):
        return self.urlopen.call_args.args[0]

    def query(self):
        return {
            name: values[0]
            for name, values in parse_qs(
                urlsplit(self.request().full_url).query
            ).items()
        }

    def test_account(self):
        self.urlopen.return_value = answer({"gcid": 1, "realCid": 4242})

        self.assertEqual(self.etoro.account(), "4242")

        request = self.request()
        self.assertEqual(request.full_url, "https://public-api.etoro.com/api/v1/me")
        self.assertEqual(request.get_header("X-api-key"), "api-key")
        self.assertEqual(request.get_header("X-user-key"), "user-key")
        uuid.UUID(request.get_header("X-request-id"))
        # A redirect copies request.headers only.
        self.assertNotIn("X-api-key", request.headers)
        self.assertNotIn("X-user-key", request.headers)

    def test_every_request_has_its_own_id(self):
        self.urlopen.return_value = answer({"realCid": 1})
        self.etoro.account()
        first = self.request().get_header("X-request-id")

        self.etoro.account()

        self.assertNotEqual(self.request().get_header("X-request-id"), first)

    def test_portfolio_is_exact(self):
        self.urlopen.return_value = answer(
            b'{"clientPortfolio": {"credit": 10.1, "positions": []}}'
        )

        portfolio, wait = self.etoro.portfolio()

        self.assertEqual(portfolio["credit"], Decimal("10.1"))
        self.assertEqual(wait, 0)
        self.assertEqual(
            self.request().full_url,
            "https://public-api.etoro.com/api/v1/trading/info/real/pnl",
        )

    def test_history(self):
        self.urlopen.return_value = answer([{"positionId": 1}])

        items, _wait = self.etoro.history("2007-01-01", 3)

        self.assertEqual(items, [{"positionId": 1}])
        self.assertEqual(
            self.query(),
            {"minDate": "2007-01-01", "page": "3", "pageSize": str(PAGE_SIZE)},
        )

    def test_balances(self):
        self.urlopen.return_value = answer({"snapshots": [{"date": "2026-01-05"}]})

        snapshots, _wait = self.etoro.balances("2026-01-01", "2026-12-23")

        self.assertEqual(snapshots, [{"date": "2026-01-05"}])
        self.assertEqual(
            self.query(),
            {
                "fromDate": "2026-01-01",
                "toDate": "2026-12-23",
                "accountTypes": "Trading",
                "displayCurrency": "USD",
            },
        )

    def test_instruments(self):
        self.urlopen.return_value = answer(
            {
                "results": [
                    {"instrumentId": 1582, "symbol": "LUMN", "displayName": "Lumen"},
                    {"instrumentId": 3275, "symbol": "SXR8.DE"},
                ],
                "pagination": {"hasNext": False},
            }
        )

        found = self.etoro.instruments([1582, 3275])

        self.assertEqual(found, {1582: ("LUMN", "Lumen"), 3275: ("SXR8.DE", None)})
        self.assertEqual(self.query(), {"instrumentsIds": "1582,3275", "pageSize": "2"})

    def test_waits_once_the_limit_is_used_up(self):
        for limits, expected in (
            ({"RateLimit_Remaining": 3, "RateLimit_Reset": 20}, 0),
            ({"RateLimit_Remaining": 0, "RateLimit_Reset": 20}, 20),
            ({"RateLimit_Remaining": 0, "RateLimit_Reset": 9999}, MAX_WAIT),
            ({"RateLimit_Remaining": 0}, DEFAULT_WAIT),
            ({}, 0),
        ):
            with self.subTest(limits):
                self.urlopen.return_value = answer([], **limits)
                self.assertEqual(self.etoro.history("2007-01-01", 1)[1], expected)

    def test_a_refusal_says_how_long_to_wait(self):
        self.urlopen.side_effect = http_error(429, Retry_After=42)

        with self.assertRaises(RateLimited) as caught:
            self.etoro.portfolio()

        self.assertEqual(caught.exception.wait, 42)

    def test_errors(self):
        for error, expected in (
            (http_error(401), InvalidCredentials),
            (http_error(403), Forbidden),
            (http_error(429), RateLimited),
            (http_error(500), EtoroError),
            (URLError("down"), EtoroError),
            (TimeoutError(), EtoroError),
        ):
            with self.subTest(error=error):
                self.urlopen.side_effect = error
                with self.assertRaises(expected):
                    self.etoro.account()

    def test_unexpected_answers(self):
        for body in (b"<html>", [], {}, None):
            with self.subTest(body=body):
                self.urlopen.return_value = answer(body)
                for call in (
                    self.etoro.account,
                    self.etoro.portfolio,
                    lambda: self.etoro.balances("2026-01-01", "2026-01-02"),
                    lambda: self.etoro.instruments([1]),
                ):
                    with self.assertRaises(EtoroError):
                        call()

    def test_history_must_be_a_list(self):
        self.urlopen.return_value = answer({"error": "nope"})

        with self.assertRaises(EtoroError):
            self.etoro.history("2007-01-01", 1)
