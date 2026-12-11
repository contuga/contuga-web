from decimal import Decimal

from django.test import SimpleTestCase

from contuga.utils import csv_safe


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
