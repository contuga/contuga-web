import json

import httpx2

API_KEY = "sk-secret-key-0123456789"
JPEG = b"\xff\xd8\xff\xe0fake-jpeg-bytes"
CATEGORIES = [("11111111-1111-1111-1111-111111111111", "Храна")]

RECEIPT_JSON = {
    "merchant": "Kaufland",
    "date": "2026-11-20",
    "total": 45.9,
    "currency_code": "EUR",
    "category_id": CATEGORIES[0][0],
    "description": "Kaufland - groceries",
    "confidence": 0.9,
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
