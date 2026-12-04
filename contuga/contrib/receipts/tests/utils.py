import dataclasses
import datetime
import json

import httpx2

from ..documents import ReceiptInput
from ..extractors.base import ReceiptContext

API_KEY = "sk-secret-key-0123456789"
JPEG = b"\xff\xd8\xff\xe0fake-jpeg-bytes"
JPEG_INPUT = ReceiptInput(kind="image", data=JPEG, mime_type="image/jpeg")
PDF = b"%PDF-1.4\nfake-pdf-bytes"
PDF_INPUT = ReceiptInput(kind="pdf", data=PDF)
RECEIPT_TEXT = "KAUFLAND\nХляб 1.20\nTOTAL 45.90 EUR"
TEXT_INPUT = ReceiptInput(
    kind="text", data=RECEIPT_TEXT.encode("utf-8"), text=RECEIPT_TEXT
)
CATEGORIES = [
    ("11111111-1111-1111-1111-111111111111", "Храна", "Хранителни стоки"),
]
TAGS = ("Lidl", "household")
INSTRUCTIONS = "Restaurants go to Eating out."

CONTEXT = ReceiptContext(
    categories=tuple(CATEGORIES),
    tags=TAGS,
    language="bg",
    currency_code="EUR",
    today=datetime.date(2026, 11, 29),
    instructions=INSTRUCTIONS,
)

RECEIPT_JSON = {
    "merchant": "Kaufland",
    "date": "2026-11-20",
    "total": 45.9,
    "currency_code": "EUR",
    "category_id": CATEGORIES[0][0],
    "description": "Kaufland - groceries",
    "confidence": 0.9,
    "merchant_tag": "Kaufland",
    "tags": ["household"],
}


class FakeTransport(httpx2.MockTransport):
    """Replies with queued responses (or raises queued exceptions)."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        super().__init__(self._handle)

    def _handle(self, request):
        self.requests.append(request)
        if not self.replies:
            raise AssertionError("Unexpected request")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            return reply(request)
        return reply

    def json_bodies(self):
        return [json.loads(request.content) for request in self.requests]


def json_response(status, body, headers=None):
    # Never retry inside the SDK during tests.
    return httpx2.Response(
        status, json=body, headers={"x-should-retry": "false", **(headers or {})}
    )


# Both fill settings off, and no instructions.
CONTEXT_OFF = dataclasses.replace(
    CONTEXT,
    categories=(),
    tags=(),
    instructions="",
    fill_category=False,
    fill_tags=False,
)


def assert_hints_and_lists(test, text):
    """The user prompt of CONTEXT: hints, lists and the instructions block."""
    test.assertIn("Bulgarian (bg)", text)
    test.assertIn("EUR", text)
    test.assertIn("2026-11-29", text)
    test.assertIn(CATEGORIES[0][1], text)
    test.assertIn(CATEGORIES[0][2], text)
    test.assertIn('["Lidl", "household"]', text)
    test.assertIn("<user_preferences>\n" + INSTRUCTIONS, text)


def assert_lists_omitted(test, text):
    """The user prompt of CONTEXT_OFF: hints only."""
    test.assertIn("Bulgarian (bg)", text)
    test.assertIn("2026-11-29", text)
    for omitted in (
        CATEGORIES[0][0],
        CATEGORIES[0][1],
        "Lidl",
        "household",
        "category_id",
        "merchant_tag",
        "tags",
        "user_preferences",
        INSTRUCTIONS,
    ):
        test.assertNotIn(omitted, text)
