import json
from decimal import Decimal
from uuid import uuid4

from django.test import SimpleTestCase

from contuga.utils import UUIDEncoder, csv_safe


class CSVSafeTestCase(SimpleTestCase):
    def test_formulas_become_text(self):
        cases = {
            "=1+2": "'=1+2",
            "+359 88": "'+359 88",
            "-cmd": "'-cmd",
            "@SUM(A1)": "'@SUM(A1)",
            "\tTab": "'\tTab",
            "\rReturn": "'\rReturn",
            "-12.50": "-12.50",
            "+3": "+3",
            "Lidl = food": "Lidl = food",
            "": "",
        }
        for value, expected in cases.items():
            with self.subTest(value):
                self.assertEqual(csv_safe(value), expected)

    def test_other_values_are_left_alone(self):
        for value in (Decimal("-1.5"), -3, None):
            with self.subTest(value):
                self.assertEqual(csv_safe(value), value)


class UUIDEncoderTestCase(SimpleTestCase):
    def test_uuids_are_encoded_as_strings(self):
        value = uuid4()

        self.assertEqual(
            json.loads(json.dumps({"id": value}, cls=UUIDEncoder)), {"id": str(value)}
        )

    def test_other_unsupported_types_still_fail(self):
        with self.assertRaises(TypeError):
            json.dumps({"id": object()}, cls=UUIDEncoder)
