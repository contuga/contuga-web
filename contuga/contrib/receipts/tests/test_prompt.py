import datetime
import json
from decimal import Decimal

from django.test import SimpleTestCase

from ..exceptions import ExtractionFailed
from ..extractors.base import ParsedReceipt
from ..extractors.prompt import (
    RECEIPT_SCHEMA,
    SYSTEM_PROMPT,
    build_user_prompt,
    parse_json_payload,
    parse_receipt_text,
    to_parsed_receipt,
)

VALID = {
    "merchant": "Лидл България",
    "date": "2026-03-05",
    "total": 23.45,
    "currency_code": "EUR",
    "category_id": "abc",
    "description": "Groceries",
    "confidence": 0.8,
}


def payload(**overrides):
    return {**VALID, **overrides}


class PromptTests(SimpleTestCase):
    def test_system_prompt_covers_the_rules(self):
        for text in ("Bulgarian", "Cyrillic", "BGN", "EUR", "DD.MM.YYYY", "YYYY-MM-DD"):
            self.assertIn(text, SYSTEM_PROMPT)
        self.assertIn("after discounts and including VAT", SYSTEM_PROMPT)
        self.assertIn("Use only an id from that list", SYSTEM_PROMPT)
        self.assertIn("JSON", SYSTEM_PROMPT)  # Needed for OpenAI json_object.

    def test_user_prompt_lists_categories(self):
        text = build_user_prompt([("id-1", "Храна"), ("id-2", "Fuel")])
        self.assertIn('{"id": "id-1", "name": "Храна"}', text)
        self.assertIn('{"id": "id-2", "name": "Fuel"}', text)

    def test_schema_requires_every_property(self):
        self.assertEqual(
            sorted(RECEIPT_SCHEMA["required"]),
            sorted(RECEIPT_SCHEMA["properties"]),
        )
        self.assertIs(RECEIPT_SCHEMA["additionalProperties"], False)


class ParseJsonPayloadTests(SimpleTestCase):
    def test_plain_json(self):
        data = parse_json_payload(json.dumps(VALID))
        self.assertEqual(data["merchant"], "Лидл България")
        # Floats are parsed as Decimal to keep the exact amount.
        self.assertEqual(data["total"], Decimal("23.45"))

    def test_fenced_json(self):
        text = "```json\n" + json.dumps(VALID, indent=2) + "\n```"
        self.assertEqual(parse_json_payload(text)["currency_code"], "EUR")

    def test_fence_without_language(self):
        text = "Here you go:\n```\n" + json.dumps(VALID) + "\n```\nThanks"
        self.assertEqual(parse_json_payload(text)["currency_code"], "EUR")

    def test_prose_before_and_after(self):
        text = "Sure! The receipt says: " + json.dumps(VALID) + " Hope it helps."
        self.assertEqual(parse_json_payload(text)["date"], "2026-03-05")

    def test_braces_inside_strings(self):
        data = payload(merchant="Shop {the best} }{", description='Says "{"')
        text = "Result {not json} " + json.dumps(data)
        parsed = parse_json_payload(text)
        self.assertEqual(parsed["merchant"], "Shop {the best} }{")
        self.assertEqual(parsed["description"], 'Says "{"')

    def test_takes_the_first_object(self):
        text = json.dumps(VALID) + "\n" + json.dumps(payload(total=1))
        self.assertEqual(parse_json_payload(text)["total"], Decimal("23.45"))

    def test_missing_keys_become_null_and_unknown_keys_are_dropped(self):
        data = parse_json_payload('{"total": 5, "store_number": 12}')
        self.assertEqual(data["total"], 5)
        self.assertIsNone(data["merchant"])
        self.assertNotIn("store_number", data)
        self.assertEqual(set(data), set(RECEIPT_SCHEMA["properties"]))

    def test_invalid(self):
        for text in (
            "",
            "   ",
            "no json here",
            "{broken",
            "[1, 2, 3]",
            '"just a string"',
            None,
            42,
        ):
            with self.subTest(text=text):
                with self.assertRaises(ExtractionFailed):
                    parse_json_payload(text)

    def test_schema_violations(self):
        for field, value in (
            ("total", "12.34"),
            ("total", True),
            ("total", [12]),
            ("date", 20260305),
            ("merchant", {"name": "x"}),
            ("currency_code", 975),
            ("category_id", 1),
            ("confidence", "high"),
        ):
            with self.subTest(field=field, value=value):
                with self.assertRaises(ExtractionFailed):
                    parse_json_payload(json.dumps(payload(**{field: value})))

    def test_nulls_are_allowed(self):
        data = parse_json_payload(json.dumps({key: None for key in VALID}))
        self.assertTrue(all(value is None for value in data.values()))


class ToParsedReceiptTests(SimpleTestCase):
    def parse(self, **overrides):
        return to_parsed_receipt(parse_json_payload(json.dumps(payload(**overrides))))

    def test_valid(self):
        self.assertEqual(
            self.parse(),
            ParsedReceipt(
                merchant="Лидл България",
                date=datetime.date(2026, 3, 5),
                total=Decimal("23.45"),
                currency_code="EUR",
                category_id="abc",
                description="Groceries",
                confidence=0.8,
            ),
        )

    def test_total_is_an_exact_decimal(self):
        self.assertEqual(self.parse(total=0.1).total, Decimal("0.1"))
        self.assertEqual(self.parse(total=12).total, Decimal("12"))
        self.assertIsNone(self.parse(total=None).total)

    def test_non_finite_total(self):
        with self.assertRaises(ExtractionFailed):
            to_parsed_receipt({**VALID, "total": Decimal("NaN")})

    def test_date_must_be_iso(self):
        for value in (
            "05.03.2026",
            "2026-02-30",
            "2026-3-5",
            "20260305",
            "2026-03-05T10:00",
        ):
            with self.subTest(value=value):
                with self.assertRaises(ExtractionFailed):
                    self.parse(date=value)
        self.assertEqual(
            self.parse(date=" 2026-03-05 ").date, datetime.date(2026, 3, 5)
        )

    def test_currency(self):
        self.assertEqual(self.parse(currency_code="bgn").currency_code, "BGN")
        for value in ("лв.", "€", "EURO", "E1R", ""):
            with self.subTest(value=value):
                with self.assertRaises(ExtractionFailed):
                    self.parse(currency_code=value)

    def test_text_is_cleaned_and_trimmed(self):
        parsed = self.parse(merchant="  Big \n Shop ", description="x" * 500)
        self.assertEqual(parsed.merchant, "Big Shop")
        self.assertEqual(len(parsed.description), 120)
        self.assertIsNone(self.parse(merchant="   ").merchant)
        self.assertIsNone(self.parse(category_id="  ").category_id)

    def test_confidence_out_of_range_is_dropped(self):
        self.assertIsNone(self.parse(confidence=7).confidence)
        self.assertEqual(self.parse(confidence=1).confidence, 1.0)

    def test_parse_receipt_text(self):
        parsed = parse_receipt_text("```json\n" + json.dumps(VALID) + "\n```")
        self.assertEqual(parsed.total, Decimal("23.45"))
