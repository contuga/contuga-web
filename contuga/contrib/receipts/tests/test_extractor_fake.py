import dataclasses
import json

from django.test import SimpleTestCase

from ..extractors.fake import FAKE_MERCHANT, FakeExtractor
from .utils import (
    CATEGORIES,
    CONTEXT,
    CONTEXT_OFF,
    JPEG_INPUT,
    PDF_INPUT,
    TEXT_INPUT,
)


class FakeExtractorTests(SimpleTestCase):
    def extract(self, context):
        return FakeExtractor().extract(JPEG_INPUT, context)

    def test_fills_everything_from_the_context(self):
        parsed = self.extract(CONTEXT)
        self.assertEqual(parsed.merchant, FAKE_MERCHANT)
        self.assertEqual(parsed.category_id, CATEGORIES[0][0])
        self.assertEqual(parsed.merchant_tag, "Fake Market")
        self.assertEqual(parsed.tags, (CONTEXT.tags[0],))

    def test_no_provided_tags(self):
        parsed = self.extract(dataclasses.replace(CONTEXT, tags=()))
        self.assertEqual(parsed.merchant_tag, "Fake Market")
        self.assertEqual(parsed.tags, ())

    def test_settings_off(self):
        parsed = self.extract(CONTEXT_OFF)
        self.assertIsNone(parsed.category_id)
        self.assertIsNone(parsed.merchant_tag)
        self.assertEqual(parsed.tags, ())

    def test_ignores_lists_of_a_switched_off_feature(self):
        context = dataclasses.replace(CONTEXT, fill_category=False, fill_tags=False)
        parsed = self.extract(context)
        self.assertIsNone(parsed.category_id)
        self.assertEqual(parsed.tags, ())

    def test_accepts_every_kind(self):
        for receipt in (JPEG_INPUT, PDF_INPUT, TEXT_INPUT):
            with self.subTest(kind=receipt.kind):
                parsed = FakeExtractor().extract(receipt, CONTEXT)
                self.assertEqual(parsed.merchant, FAKE_MERCHANT)

    def test_answers_with_the_first_allowed_values(self):
        schema = {
            "type": "object",
            "properties": {
                "sector": {"type": ["string", "null"], "enum": [None, "10", "15"]},
                "note": {"type": "string"},
                "count": {"type": "integer"},
                "items": {"type": "array"},
            },
        }

        answer = FakeExtractor().answer("", "", schema, "q")

        self.assertEqual(
            json.loads(answer),
            {"sector": "10", "note": "fake", "count": 1, "items": []},
        )

    def test_answers_booleans_and_leaves_untyped_values_null(self):
        schema = {
            "type": "object",
            "properties": {"flag": {"type": "boolean"}, "other": {}},
        }
        answer = FakeExtractor().answer("", "", schema, "q")
        self.assertEqual(json.loads(answer), {"flag": True, "other": None})
