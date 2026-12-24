from decimal import Decimal

from django.test import SimpleTestCase

from .. import summary


class ByCurrencyTestCase(SimpleTestCase):
    def test_sums_per_currency_ordered_by_code(self):
        pairs = [(Decimal("5"), "USD"), (Decimal("2"), "EUR"), (Decimal("3"), "USD")]

        self.assertEqual(
            summary.by_currency(pairs),
            [
                {"currency": "EUR", "amount": Decimal("2")},
                {"currency": "USD", "amount": Decimal("8")},
            ],
        )

    def test_unknown_amounts_are_skipped(self):
        pairs = [(None, "USD"), (Decimal("2"), "EUR")]

        self.assertEqual(
            summary.by_currency(pairs), [{"currency": "EUR", "amount": Decimal("2")}]
        )
