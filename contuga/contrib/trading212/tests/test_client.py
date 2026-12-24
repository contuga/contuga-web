import io
import json
import time
from decimal import Decimal
from email.message import Message
from unittest import mock
from urllib.error import HTTPError, URLError

from django.test import SimpleTestCase

from ..client import (
    DEFAULT_WAIT,
    MAX_WAIT,
    Client,
    InvalidCredentials,
    RateLimited,
    Trading212Error,
)


def headers(**values):
    message = Message()
    for name, value in values.items():
        message[f"x-ratelimit-{name}"] = str(value)
    return message


def answer(body, **limits):
    response = mock.MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = (
        body if isinstance(body, bytes) else json.dumps(body).encode()
    )
    response.headers = headers(**limits)
    return response


def http_error(code, **limits):
    return HTTPError("https://example.com", code, "", headers(**limits), io.BytesIO())


class ClientTestCase(SimpleTestCase):
    def setUp(self):
        patcher = mock.patch("contuga.contrib.trading212.client.urlopen")
        self.urlopen = patcher.start()
        self.addCleanup(patcher.stop)
        self.client_212 = Client("key", "secret")

    def test_account(self):
        self.urlopen.return_value = answer({"id": 7, "currencyCode": "EUR"})

        self.assertEqual(self.client_212.account(), ("7", "EUR"))

        request = self.urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://live.trading212.com/api/v0/equity/account/info",
        )
        self.assertEqual(request.get_header("Authorization"), "Basic a2V5OnNlY3JldA==")
        # A redirect copies request.headers only.
        self.assertNotIn("Authorization", request.headers)

    def test_cash_is_exact(self):
        self.urlopen.return_value = answer(
            b'{"total": 10.1, "free": 1, "invested": 9.3, "ppl": -0.2, "result": 5}'
        )

        self.assertEqual(
            self.client_212.cash(),
            {
                "total": Decimal("10.1"),
                "free": Decimal("1"),
                "invested": Decimal("9.3"),
                "ppl": Decimal("-0.2"),
            },
        )

    def test_history_pages(self):
        self.urlopen.return_value = answer(
            {"items": [{"a": 1}], "nextPagePath": "limit=50&cursor=abc"}
        )
        self.assertEqual(self.client_212.history("transactions").next_query, "")

        self.urlopen.return_value = answer(
            {
                "items": [{"a": 1}],
                "nextPagePath": "https://evil.example/x?limit=50&cursor=abc",
            }
        )
        page = self.client_212.history("transactions")
        self.assertEqual(page.next_query, "limit=50&cursor=abc")

        self.urlopen.return_value = answer({"items": [], "nextPagePath": None})
        page = self.client_212.history("transactions", page.next_query)
        self.assertEqual((page.items, page.next_query), ([], ""))
        self.assertEqual(
            self.urlopen.call_args.args[0].full_url,
            "https://live.trading212.com/api/v0/equity/history/transactions"
            "?limit=50&cursor=abc",
        )

    def test_waits_once_the_limit_is_used_up(self):
        body = {"items": [], "nextPagePath": None}
        now = int(time.time())
        for limits, expected in (
            ({"remaining": 3, "reset": now + 20}, range(0, 1)),
            ({"remaining": 0, "reset": now + 20}, range(18, 22)),
            ({"remaining": 0, "reset": now + 9999}, range(MAX_WAIT, MAX_WAIT + 1)),
            ({"remaining": 0}, range(DEFAULT_WAIT, DEFAULT_WAIT + 1)),
            ({}, range(0, 1)),
        ):
            with self.subTest(limits):
                self.urlopen.return_value = answer(body, **limits)
                self.assertIn(self.client_212.history("dividends").wait, expected)

    def test_errors(self):
        for error, expected in (
            (http_error(401), InvalidCredentials),
            (http_error(403), InvalidCredentials),
            (http_error(429), RateLimited),
            (http_error(500), Trading212Error),
            (URLError("down"), Trading212Error),
            (TimeoutError(), Trading212Error),
        ):
            with self.subTest(error=error):
                self.urlopen.side_effect = error
                with self.assertRaises(expected):
                    self.client_212.account()

    def test_unexpected_answers(self):
        for body in (b"<html>", [], {}, None):
            with self.subTest(body=body):
                self.urlopen.return_value = answer(body)
                for call in (
                    self.client_212.account,
                    self.client_212.cash,
                    lambda: self.client_212.history("transactions"),
                ):
                    with self.assertRaises(Trading212Error):
                        call()

    def test_holdings_must_be_a_list(self):
        for body in ({"items": []}, None):
            with self.subTest(body=body):
                self.urlopen.return_value = answer(body)
                with self.assertRaises(Trading212Error):
                    self.client_212.portfolio()

        self.urlopen.return_value = answer([])
        self.assertEqual(self.client_212.portfolio().items, [])
