from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase, TestCase

from contuga.contrib.budgets.models import Budget
from contuga.mixins import TestMixin

from .. import constants
from ..utils import overview
from ..utils.overview import (
    generate_overview,
    get_previous_period,
    get_total_balances,
)
from . import utils as test_utils


class PreviousPeriodTestCase(SimpleTestCase):
    def test_monthly_period_is_shifted_by_its_number_of_months(self):
        self.assertEqual(
            get_previous_period(date(2025, 7, 1), date(2025, 12, 5), constants.MONTHS),
            (date(2025, 1, 1), date(2025, 6, 5)),
        )

    def test_monthly_period_across_a_year(self):
        self.assertEqual(
            get_previous_period(date(2025, 11, 1), date(2026, 2, 28), constants.MONTHS),
            (date(2025, 7, 1), date(2025, 10, 28)),
        )

    def test_daily_period_ends_the_day_before_and_has_the_same_length(self):
        self.assertEqual(
            get_previous_period(date(2025, 11, 6), date(2025, 12, 5), constants.DAYS),
            (date(2025, 10, 7), date(2025, 11, 5)),
        )


class OverviewTestCase(TestCase, TestMixin):
    start_date = date(2025, 7, 1)
    end_date = date(2025, 12, 5)

    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(currency=self.currency)

    def generate(self, **kwargs):
        return generate_overview(
            user=self.user,
            start_date=self.start_date,
            end_date=self.end_date,
            **kwargs,
        )

    def test_periods(self):
        result = self.generate()

        self.assertEqual(
            result["period"],
            {"start_date": date(2025, 7, 1), "end_date": date(2025, 12, 5)},
        )
        self.assertEqual(
            result["previous_period"],
            {"start_date": date(2025, 1, 1), "end_date": date(2025, 6, 5)},
        )

    def test_totals_for_the_period_and_the_previous_one(self):
        self.create_income(amount=Decimal("1000"), date=date(2025, 9, 1))
        self.create_expenditure(amount=Decimal("250"), date=date(2025, 12, 5))
        self.create_income(amount=Decimal("800"), date=date(2025, 3, 1))
        self.create_expenditure(amount=Decimal("1000"), date=date(2025, 6, 5))
        # Between the previous period's end and the period's start.
        self.create_income(amount=Decimal("5000"), date=date(2025, 6, 20))

        with self.assertNumQueries(6):
            result = self.generate()

        summary = result["currencies"][0]
        self.assertEqual(
            summary["currency"],
            {"pk": self.currency.pk, "code": "EUR", "name": "Euro"},
        )
        self.assertEqual(
            {key: summary[key] for key in ("income", "expenditures", "net")},
            {
                "income": Decimal("1000"),
                "expenditures": Decimal("250"),
                "net": Decimal("750"),
            },
        )
        self.assertEqual(summary["savings_rate"], Decimal("75.0"))
        self.assertEqual(
            summary["previous"],
            {
                "income": Decimal("800"),
                "expenditures": Decimal("1000"),
                "net": Decimal("-200"),
                "savings_rate": Decimal("-25.0"),
            },
        )

    def test_sections_only_run_their_own_queries(self):
        food = self.create_category(name="Food")
        self.create_expenditure(
            amount=Decimal("30"), category=food, date=date(2025, 9, 1)
        )
        cases = [
            # The totals always run, plus one query per section.
            (frozenset(), 1),
            (frozenset({overview.SPENDING}), 2),
            (frozenset({overview.SPENDING, overview.TAGS}), 3),
            (frozenset({overview.LARGEST}), 2),
            (frozenset({overview.BUDGETS}), 2),
            # The settings lookup, then balances and rates with a base currency.
            (frozenset({overview.CONVERTED}), 2),
        ]

        for sections, queries in cases:
            with self.subTest(sorted(sections)), self.assertNumQueries(queries):
                result = self.generate(sections=sections)

        summary = self.generate(sections=frozenset())["currencies"][0]
        self.assertEqual(summary["expenditures"], Decimal("30"))
        self.assertEqual(summary["categories"], [])
        self.assertEqual(summary["largest_expenditures"], [])
        self.assertIsNone(result["converted"])

    def test_savings_rate_is_empty_without_income(self):
        self.create_expenditure(amount=Decimal("250"), date=date(2025, 9, 1))

        summary = self.generate()["currencies"][0]

        self.assertIsNone(summary["savings_rate"])
        self.assertIsNone(summary["previous"]["savings_rate"])

    def test_transfers_are_left_out(self):
        savings = self.create_account(name="Savings", currency=self.currency)
        self.create_income(amount=Decimal("1000"), date=date(2025, 9, 1))
        test_utils.create_transfer(
            self.account, savings, Decimal("400"), date(2025, 9, 2)
        )

        summary = self.generate()["currencies"][0]

        self.assertEqual(summary["income"], Decimal("1000"))
        self.assertEqual(summary["expenditures"], Decimal("0"))
        self.assertEqual(summary["categories"], [])

    def test_each_currency_is_summarized_separately(self):
        dollar = self.create_currency(name="US Dollar", code="USD")
        dollar_account = self.create_account(name="Dollars", currency=dollar)
        self.create_income(amount=Decimal("100"), date=date(2025, 9, 1))
        self.create_income(
            amount=Decimal("70"), account=dollar_account, date=date(2025, 9, 1)
        )

        result = self.generate()

        self.assertEqual(
            [
                (summary["currency"]["code"], summary["income"])
                for summary in result["currencies"]
            ],
            [("EUR", Decimal("100")), ("USD", Decimal("70"))],
        )

    def test_other_users_and_inactive_accounts_are_left_out(self):
        other_user = self.create_user(
            email="richard.roe@example.com", password="password"
        )
        other_account = self.create_account(owner=other_user, currency=self.currency)
        self.create_income(
            amount=Decimal("999"),
            account=other_account,
            author=other_user,
            date=date(2025, 9, 1),
        )
        inactive = self.create_account(
            name="Old", currency=self.currency, is_active=False
        )
        self.create_income(
            amount=Decimal("50"), account=inactive, date=date(2025, 9, 1)
        )

        self.assertEqual(self.generate()["currencies"], [])

    def test_spending_by_category_largest_first(self):
        food = self.create_category(name="Food")
        rent = self.create_category(name="Rent")
        self.create_expenditure(
            amount=Decimal("30"), category=food, date=date(2025, 9, 1)
        )
        self.create_expenditure(
            amount=Decimal("45"), category=food, date=date(2025, 9, 2)
        )
        self.create_expenditure(
            amount=Decimal("500"), category=rent, date=date(2025, 9, 1)
        )
        self.create_expenditure(amount=Decimal("20"), date=date(2025, 9, 1))
        # Outside the period.
        self.create_expenditure(
            amount=Decimal("900"), category=food, date=date(2025, 6, 1)
        )
        # Income doesn't count as spending.
        self.create_income(amount=Decimal("700"), category=food, date=date(2025, 9, 1))

        categories = self.generate()["currencies"][0]["categories"]

        self.assertEqual(
            categories,
            [
                {"pk": rent.pk, "name": "Rent", "amount": Decimal("500")},
                {"pk": food.pk, "name": "Food", "amount": Decimal("75")},
                {"pk": None, "name": None, "amount": Decimal("20")},
            ],
        )

    def test_daily_reports_compare_with_the_days_before(self):
        self.create_income(amount=Decimal("10"), date=date(2025, 11, 30))
        self.create_income(amount=Decimal("20"), date=date(2025, 11, 29))
        self.create_income(amount=Decimal("40"), date=date(2025, 11, 28))

        result = generate_overview(
            user=self.user,
            start_date=date(2025, 11, 30),
            end_date=date(2025, 11, 30),
            report_unit=constants.DAYS,
        )

        self.assertEqual(
            result["previous_period"],
            {"start_date": date(2025, 11, 29), "end_date": date(2025, 11, 29)},
        )
        summary = result["currencies"][0]
        self.assertEqual(summary["income"], Decimal("10"))
        self.assertEqual(summary["previous"]["income"], Decimal("20"))

    def test_budgets_for_the_month_of_the_end_date(self):
        food = self.create_category(name="Food")
        dollar = self.create_currency(name="US Dollar", code="USD")
        Budget.objects.create(
            author=self.user, category=food, currency=self.currency, amount=100
        )
        Budget.objects.create(
            author=self.user, category=food, currency=dollar, amount=50
        )
        self.create_expenditure(
            amount=Decimal("30"), category=food, date=date(2025, 12, 5)
        )
        # Earlier in the period, but before the end date's month.
        self.create_expenditure(
            amount=Decimal("70"), category=food, date=date(2025, 11, 30)
        )

        result = self.generate()

        self.assertEqual(result["budget_month"], date(2025, 12, 1))
        budgets = result["currencies"][0]["budgets"]
        self.assertEqual(
            [(b["currency"]["code"], b["spent"], b["status"]) for b in budgets],
            [("EUR", Decimal("30"), "on_track")],
        )

    def test_category_trends_keep_the_top_five_and_add_up_the_rest(self):
        categories = [
            self.create_category(name=name)
            for name in ("A", "B", "C", "D", "E", "F", "G")
        ]
        # A is the largest, G the smallest. F and G fold into "other".
        for amount, category in zip(range(70, 0, -10), categories):
            self.create_expenditure(
                amount=Decimal(amount), category=category, date=date(2025, 11, 3)
            )
        self.create_expenditure(
            amount=Decimal("5"), category=categories[-1], date=date(2025, 12, 1)
        )

        trends = self.generate()["currencies"][0]["category_trends"]

        self.assertEqual(
            trends["periods"],
            [date(2025, month, 1) for month in range(7, 13)],
        )
        zero = [Decimal("0")] * 4
        self.assertEqual(
            [(c["name"], c["amounts"]) for c in trends["categories"]],
            [
                ("A", zero + [Decimal("70"), Decimal("0")]),
                ("B", zero + [Decimal("60"), Decimal("0")]),
                ("C", zero + [Decimal("50"), Decimal("0")]),
                ("D", zero + [Decimal("40"), Decimal("0")]),
                ("E", zero + [Decimal("30"), Decimal("0")]),
            ],
        )
        self.assertEqual(trends["other"], zero + [Decimal("30"), Decimal("5")])

    def test_daily_category_trends_have_one_period_per_day(self):
        self.create_expenditure(amount=Decimal("8"), date=date(2025, 11, 29))

        result = generate_overview(
            user=self.user,
            start_date=date(2025, 11, 28),
            end_date=date(2025, 11, 30),
            report_unit=constants.DAYS,
        )

        trends = result["currencies"][0]["category_trends"]
        self.assertEqual(
            trends["periods"],
            [date(2025, 11, 28), date(2025, 11, 29), date(2025, 11, 30)],
        )
        self.assertEqual(
            trends["categories"],
            [
                {
                    "pk": None,
                    "name": None,
                    "amounts": [Decimal("0"), Decimal("8"), Decimal("0")],
                }
            ],
        )

    def test_currency_with_only_income_has_empty_spending(self):
        self.create_income(amount=Decimal("100"), date=date(2025, 9, 1))

        summary = self.generate()["currencies"][0]

        self.assertEqual(summary["categories"], [])
        self.assertEqual(summary["tags"], [])
        self.assertEqual(summary["largest_expenditures"], [])
        self.assertEqual(summary["category_trends"]["categories"], [])
        self.assertEqual(summary["category_trends"]["other"], [Decimal("0")] * 6)

    def test_spending_by_tag_counts_a_transaction_for_each_of_its_tags(self):
        trip = self.create_tag(name="Trip")
        food = self.create_tag(name="Food")
        self.create_expenditure(
            amount=Decimal("40"), tags=[trip, food], date=date(2025, 9, 1)
        )
        self.create_expenditure(
            amount=Decimal("100"), tags=[trip], date=date(2025, 9, 2)
        )
        self.create_expenditure(amount=Decimal("15"), date=date(2025, 9, 3))
        self.create_income(amount=Decimal("500"), tags=[food], date=date(2025, 9, 3))

        tags = self.generate()["currencies"][0]["tags"]

        self.assertEqual(
            tags,
            [
                {"pk": trip.pk, "name": "Trip", "amount": Decimal("140")},
                {"pk": food.pk, "name": "Food", "amount": Decimal("40")},
            ],
        )

    def test_largest_expenditures_per_currency(self):
        dollar = self.create_currency(name="US Dollar", code="USD")
        dollar_account = self.create_account(name="Dollars", currency=dollar)
        rent = self.create_category(name="Rent")
        for amount in range(1, 13):
            self.create_expenditure(amount=Decimal(amount), date=date(2025, 9, amount))
        big = self.create_expenditure(
            amount=Decimal("900"),
            category=rent,
            description="September rent",
            date=date(2025, 9, 1),
        )
        self.create_expenditure(
            amount=Decimal("5"), account=dollar_account, date=date(2025, 9, 1)
        )
        savings = self.create_account(name="Savings", currency=self.currency)
        test_utils.create_transfer(
            self.account, savings, Decimal("5000"), date(2025, 9, 1)
        )

        euro, dollars = self.generate()["currencies"]

        largest = euro["largest_expenditures"]
        self.assertEqual(
            [item["amount"] for item in largest],
            [Decimal(amount) for amount in (900, 12, 11, 10, 9, 8, 7, 6, 5, 4)],
        )
        self.assertEqual(
            largest[0],
            {
                "pk": big.pk,
                "date": date(2025, 9, 1),
                "amount": Decimal("900"),
                "description": "September rent",
                "category": "Rent",
                "account": self.account.name,
            },
        )
        self.assertEqual(
            [item["amount"] for item in dollars["largest_expenditures"]],
            [Decimal("5")],
        )


class TotalBalancesTestCase(SimpleTestCase):
    def account(self, code, balances):
        return {
            "currency": {"code": code, "name": code},
            "reports": [{"balance": balance} for balance in balances],
        }

    def test_sums_balances_per_currency_with_more_than_one_account(self):
        reports = [
            self.account("EUR", [Decimal("10"), Decimal("20")]),
            self.account("USD", [Decimal("5"), Decimal("6")]),
            self.account("EUR", [Decimal("-3"), Decimal("0")]),
        ]

        self.assertEqual(
            get_total_balances(reports),
            {("EUR", "EUR"): [Decimal("7"), Decimal("20")]},
        )
