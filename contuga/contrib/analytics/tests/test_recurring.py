from datetime import date, timedelta
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.test import SimpleTestCase, TestCase

from contuga.mixins import TestMixin

from ..utils import recurring
from . import utils as test_utils


class NormalizeTestCase(SimpleTestCase):
    def test_drops_case_digits_and_punctuation(self):
        cases = {
            "Netflix 12/2025": "netflix",
            "NETFLIX - 01.2026": "netflix",
            "  Rent   flat #3 ": "rent flat",
            "Наем 2025": "наем",
            "2025/12": "",
        }

        for description, expected in cases.items():
            with self.subTest(description):
                self.assertEqual(recurring.normalize(description), expected)


class RecurringPaymentsTestCase(TestCase, TestMixin):
    end_date = date(2025, 12, 15)

    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(currency=self.currency)
        self.streaming = self.create_category(name="Streaming")

    def pay(self, description, amount, dates, **kwargs):
        return [
            self.create_expenditure(
                amount=Decimal(amount), description=description, date=day, **kwargs
            )
            for day in dates
        ]

    def monthly(self, count, last=date(2025, 12, 3)):
        return [
            last - relativedelta(months=months) for months in reversed(range(count))
        ]

    def find(self):
        return recurring.find_recurring_payments(self.user, self.end_date)

    def test_monthly_subscription(self):
        transactions = self.pay(
            "Netflix 2025",
            "15.99",
            self.monthly(5),
            category=self.streaming,
        )

        with self.assertNumQueries(1):
            result = self.find()

        self.assertEqual(result["start_date"], date(2024, 11, 15))
        self.assertEqual(
            result["payments"],
            [
                {
                    "description": "Netflix 2025",
                    "category": "Streaming",
                    "currency": {"code": "EUR", "name": "Euro"},
                    "frequency": recurring.MONTHLY,
                    "amount": Decimal("15.99"),
                    "monthly_amount": Decimal("15.99"),
                    "occurrences": 5,
                    "last_date": date(2025, 12, 3),
                    "next_date": date(2026, 1, 3),
                    "last_transaction": transactions[-1].pk,
                }
            ],
        )
        self.assertEqual(
            result["totals"],
            [
                {
                    "currency": {"code": "EUR", "name": "Euro"},
                    "monthly_amount": Decimal("15.99"),
                }
            ],
        )

    def test_frequencies_and_monthly_cost(self):
        last = date(2025, 12, 10)
        self.pay("Gym", "10", [last - timedelta(weeks=w) for w in reversed(range(6))])
        self.pay(
            "Water bill",
            "30",
            [last - relativedelta(months=3 * q) for q in reversed(range(3))],
        )
        self.pay(
            "Domain",
            "120",
            [date(2024, 12, 1), date(2025, 6, 1), date(2025, 12, 1)],
        )

        payments = {p["description"]: p for p in self.find()["payments"]}

        self.assertEqual(payments["Gym"]["frequency"], recurring.WEEKLY)
        self.assertEqual(payments["Gym"]["monthly_amount"], Decimal("43.33"))
        self.assertEqual(payments["Water bill"]["frequency"], recurring.QUARTERLY)
        self.assertEqual(payments["Water bill"]["monthly_amount"], Decimal("10.00"))
        # Every six months isn't one of the frequencies.
        self.assertNotIn("Domain", payments)

    def test_yearly_payment_needs_only_two_payments(self):
        # Three can't fit in the 13-month window; the 2023 one falls outside.
        self.pay("Insurance", "240", [date(2023, 11, 20)])
        self.pay("Insurance", "240", [date(2024, 11, 20), date(2025, 11, 20)])

        payments = self.find()["payments"]

        self.assertEqual(
            [
                (p["frequency"], p["occurrences"], p["monthly_amount"], p["next_date"])
                for p in payments
            ],
            [(recurring.YEARLY, 2, Decimal("20.00"), date(2026, 11, 20))],
        )

    def test_two_payments_are_not_enough_for_other_patterns(self):
        cases = {
            "two monthly": ("Phone", ["20", "20"], self.monthly(2)),
            "yearly amounts too different": (
                "Insurance",
                ["100", "300"],
                [date(2024, 11, 20), date(2025, 11, 20)],
            ),
            "ten months apart": (
                "Club",
                ["50", "50"],
                [date(2025, 2, 1), date(2025, 12, 1)],
            ),
        }

        for case, (description, amounts, dates) in cases.items():
            with self.subTest(case):
                for amount, day in zip(amounts, dates):
                    self.create_expenditure(
                        amount=Decimal(amount), description=description, date=day
                    )

                self.assertEqual(self.find()["payments"], [])

    def test_ordered_by_monthly_cost(self):
        self.pay("Music", "9.99", self.monthly(4))
        self.pay("Rent", "800", self.monthly(4))

        self.assertEqual(
            [p["description"] for p in self.find()["payments"]], ["Rent", "Music"]
        )

    def test_similar_descriptions_are_grouped(self):
        dates = self.monthly(3)
        self.create_expenditure(
            amount=Decimal("15"), description="Netflix 10/2025", date=dates[0]
        )
        self.create_expenditure(
            amount=Decimal("15"), description="NETFLIX 11/2025", date=dates[1]
        )
        self.create_expenditure(
            amount=Decimal("15"), description="netflix - 12/2025", date=dates[2]
        )

        payments = self.find()["payments"]

        self.assertEqual(len(payments), 1)
        self.assertEqual(payments[0]["description"], "netflix - 12/2025")

    def test_amounts_may_vary_a_little(self):
        self.pay("Electricity", "50", self.monthly(4)[:2])
        self.pay("Electricity", "58", self.monthly(4)[2:])

        self.assertEqual(self.find()["payments"][0]["amount"], Decimal("54.00"))

    def test_not_recurring(self):
        cases = {
            "too few": ("Netflix", ["15", "15"], self.monthly(2)),
            "irregular dates": (
                "Groceries",
                ["15"] * 4,
                [
                    date(2025, 9, 1),
                    date(2025, 9, 3),
                    date(2025, 11, 20),
                    date(2025, 12, 1),
                ],
            ),
            "different amounts": (
                "Restaurant",
                ["10", "60", "25", "90"],
                self.monthly(4),
            ),
            "ended": (
                "Old gym",
                ["30"] * 4,
                self.monthly(4, last=date(2025, 10, 20)),
            ),
        }

        for case, (description, amounts, dates) in cases.items():
            with self.subTest(case):
                for amount, day in zip(amounts, dates):
                    self.create_expenditure(
                        amount=Decimal(amount), description=description, date=day
                    )

                self.assertEqual(self.find()["payments"], [])

    def test_one_missed_month_still_counts(self):
        dates = self.monthly(7)
        del dates[3]
        self.pay("Phone", "20", dates)

        self.assertEqual(self.find()["payments"][0]["frequency"], recurring.MONTHLY)

    def test_left_out_transactions(self):
        savings = self.create_account(name="Savings", currency=self.currency)
        inactive = self.create_account(
            name="Old", currency=self.currency, is_active=False
        )
        for day in self.monthly(4):
            test_utils.create_transfer(self.account, savings, Decimal("100"), day)
            self.create_income(amount=Decimal("2000"), description="Salary", date=day)
        # The test helper fills in a default description, so blank it after.
        for transaction in self.pay("Blank", "15", self.monthly(4)):
            transaction.description = ""
            transaction.save()
        self.pay("Rent", "800", self.monthly(4), account=inactive)
        other_user = self.create_user(email="richard.roe@example.com")
        other_account = self.create_account(owner=other_user, currency=self.currency)
        self.pay(
            "Netflix", "15", self.monthly(4), account=other_account, author=other_user
        )

        self.assertEqual(self.find()["payments"], [])

    def test_currencies_are_kept_apart(self):
        dollar = self.create_currency(name="US Dollar", code="USD")
        dollar_account = self.create_account(name="Dollars", currency=dollar)
        self.pay("Cloud", "5", self.monthly(4))
        self.pay("Cloud", "6", self.monthly(4), account=dollar_account)

        result = self.find()

        self.assertEqual(
            sorted((p["currency"]["code"], p["amount"]) for p in result["payments"]),
            [("EUR", Decimal("5.00")), ("USD", Decimal("6.00"))],
        )
        self.assertEqual(
            [(t["currency"]["code"], t["monthly_amount"]) for t in result["totals"]],
            [("EUR", Decimal("5.00")), ("USD", Decimal("6.00"))],
        )

    def test_descriptions_of_only_digits_are_ignored(self):
        self.pay("2025/12", "15.99", self.monthly(5))

        self.assertEqual(self.find()["payments"], [])

    def test_a_monthly_median_with_many_stray_payments_is_not_recurring(self):
        self.pay(
            "Gym",
            "30",
            [
                date(2025, 8, 1),
                date(2025, 9, 1),
                date(2025, 10, 1),
                date(2025, 10, 31),
                date(2025, 11, 5),
                date(2025, 11, 10),
            ],
        )

        self.assertEqual(self.find()["payments"], [])
