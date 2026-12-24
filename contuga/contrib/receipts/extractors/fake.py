import json
from decimal import Decimal

from django.utils import timezone

from . import base

FAKE_MERCHANT = "Fake Market"
FAKE_TOTAL = Decimal("12.34")
FAKE_CURRENCY = "BGN"
FAKE_DESCRIPTION = "Bread, milk and apples"
INVALID_KEY = "invalid"
FAKE_MODELS = ["fake-model-b", "fake-model-a", "fake-model-b"]


class FakeExtractor(base.ReceiptExtractor):
    """Deterministic extractor for tests, e2e runs and local development.

    Selected with ``RECEIPT_EXTRACTOR_OVERRIDE = "fake"``. Makes no requests.
    """

    provider = "fake"

    def extract(self, receipt, context):
        # Accepts every kind of receipt and ignores its content.
        categories = context.categories if context.fill_category else ()
        tags = context.tags if context.fill_tags else ()
        return base.ParsedReceipt(
            merchant=FAKE_MERCHANT,
            date=timezone.localdate(),
            total=FAKE_TOTAL,
            currency_code=FAKE_CURRENCY,
            category_id=str(categories[0][0]) if categories else None,
            description=FAKE_DESCRIPTION,
            confidence=0.9,
            merchant_tag=FAKE_MERCHANT if context.fill_tags else None,
            tags=tags[:1],
        )

    def answer(self, system, text, schema, name):
        return json.dumps(example(schema))

    def verify_key(self):
        if self.api_key == INVALID_KEY:
            raise base.invalid_key_error()

    def list_models(self):
        self.verify_key()
        return self.sort_models(FAKE_MODELS)


def example(schema):
    """The first allowed value of every property, so answers are predictable."""
    if "enum" in schema:
        return next(value for value in schema["enum"] if value is not None)
    kind = schema.get("type")
    kinds = kind if isinstance(kind, list) else [kind]
    if "object" in kinds:
        return {key: example(value) for key, value in schema["properties"].items()}
    if "array" in kinds:
        return []
    if "string" in kinds:
        return "fake"
    if "integer" in kinds or "number" in kinds:
        return 1
    if "boolean" in kinds:
        return True
    return None
