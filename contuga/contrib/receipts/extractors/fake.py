from decimal import Decimal

from django.utils import timezone

from contuga.contrib.ai.providers.fake import FakeProvider

from . import base

FAKE_MERCHANT = "Fake Market"
FAKE_TOTAL = Decimal("12.34")
FAKE_CURRENCY = "BGN"
FAKE_DESCRIPTION = "Bread, milk and apples"


class FakeExtractor(base.ReceiptExtractor, FakeProvider):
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
