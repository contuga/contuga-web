from datetime import date
from decimal import Decimal

from django.test import TestCase

from contuga.contrib.currencies.models import ExchangeRate
from contuga.contrib.transactions.models import Transaction
from contuga.mixins import TestMixin

from .. import utils
from ..ask import query as q
from ..ask.query import Choice, Query, normalize
from ..ask.run import run

START, END = date(2026, 1, 1), date(2026, 3, 31)


class RunTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Cash", currency=self.currency)
        self.food = self.create_category(name="Food")
        self.fun = self.create_category(name="Fun")

    def spend(self, amount, day=date(2026, 1, 10), **kwargs):
        kwargs.setdefault("category", self.food)
        return self.create_expenditure(amount=Decimal(amount), date=day, **kwargs)

    def earn(self, amount, day=date(2026, 1, 10), **kwargs):
        kwargs.setdefault("category", self.fun)
        return self.create_income(amount=Decimal(amount), date=day, **kwargs)

    def results(self, measure=q.SPENDING, **kwargs):
        kwargs = {"start_date": START, "end_date": END, **kwargs}
        return run(self.user, normalize(Query(measure=measure, **kwargs)))

    def result(self, *args, **kwargs):
        [result] = self.results(*args, **kwargs)
        return result

    def points(self, result, index=0):
        return dict(
            zip(
                result["labels"],
                (value and Decimal(value) for value in result["series"][index]["data"]),
            )
        )


class MeasuresTestCase(RunTestCase):
    def setUp(self):
        super().setUp()
        self.spend("30")
        self.spend("10")
        self.earn("100")

    def figure(self, measure):
        result = self.result(measure)
        self.assertEqual(result["chart"], q.FIGURE)
        return result["rows"][0][1]

    def test_figures(self):
        self.assertEqual(self.figure(q.SPENDING), "40.00 EUR")
        self.assertEqual(self.figure(q.INCOME), "100.00 EUR")
        self.assertEqual(self.figure(q.NET), "60.00 EUR")
        self.assertEqual(self.figure(q.COUNT), "2")
        self.assertEqual(self.figure(q.AVERAGE), "20.00 EUR")
        self.assertEqual(self.figure(q.SAVINGS_RATE), "60.0%")

    def test_matches_the_overview(self):
        self.spend("7", date(2026, 3, 1), category=self.fun)
        overview = utils.generate_overview(self.user, START, END)["currencies"][0]

        points = self.points(self.result(group_by=q.CATEGORY))
        self.assertEqual(
            points, {item["name"]: item["amount"] for item in overview["categories"]}
        )
        self.assertEqual(sum(points.values()), overview["expenditures"])

    def test_nothing_found(self):
        self.assertEqual(self.results(start_date=date(2026, 3, 1)), [])


class ScopeTestCase(RunTestCase):
    def test_leaves_out_other_users_transfers_and_inactive_accounts(self):
        self.spend("10")
        savings = self.create_account(name="Savings", currency=self.currency)
        out = self.spend("500")
        Transaction.objects.create(
            type="income",
            amount=500,
            author=self.user,
            account=savings,
            date=date(2026, 1, 10),
            expenditure_counterpart=out,
        )
        closed = self.create_account(name="Closed", currency=self.currency)
        self.spend("900", account=closed)
        closed.is_active = False
        closed.save()
        other = self.create_user(email="jane@example.com")
        theirs = self.create_account(name="T", owner=other, currency=self.currency)
        self.spend("70", author=other, account=theirs)

        self.assertEqual(self.points(self.result()), {"Expenditures": Decimal("10")})
        rows = self.result(group_by=q.TRANSACTION)["rows"]
        self.assertEqual([row[4] for row in rows], ["10.00 EUR"])

    def test_even_when_the_query_names_another_users_category(self):
        other = self.create_user(email="jane@example.com")
        theirs = self.create_category(name="Theirs", author=other)
        account = self.create_account(name="T", owner=other, currency=self.currency)
        self.spend("70", author=other, account=account, category=theirs)

        choice = Choice(theirs.pk, theirs.name)
        self.assertEqual(self.results(categories=(choice,)), [])


class GroupsTestCase(RunTestCase):
    def test_empty_periods_are_shown(self):
        self.spend("10")
        self.spend("5", date(2026, 3, 2))

        self.assertEqual(
            self.points(self.result(group_by=q.MONTH, chart=q.LINE)),
            {"Jan 2026": 10, "Feb 2026": 0, "Mar 2026": 5},
        )

    def test_weeks_start_on_monday_even_before_the_period(self):
        self.spend("10", date(2026, 1, 1))

        result = self.result(group_by=q.WEEK)
        self.assertEqual(result["labels"][0], "12/29/2025")
        self.assertEqual(Decimal(result["series"][0]["data"][0]), 10)
        self.assertEqual(len(result["labels"]), 14)

    def test_weekdays(self):
        self.spend("10", date(2026, 1, 5))  # A Monday.
        self.spend("4", date(2026, 1, 11))

        points = self.points(self.result(group_by=q.WEEKDAY))
        self.assertEqual(len(points), 7)
        self.assertEqual((points["Monday"], points["Sunday"]), (10, 4))

    def test_accounts_and_years(self):
        self.spend("10")
        self.assertEqual(self.points(self.result(group_by=q.ACCOUNT)), {"Cash": 10})
        self.assertEqual(self.points(self.result(group_by=q.YEAR)), {"2026": 10})

    def test_uncategorised(self):
        transaction = self.spend("10")
        self.spend("3")
        Transaction.objects.filter(pk=transaction.pk).update(category=None)

        self.assertEqual(
            self.points(self.result(group_by=q.CATEGORY)),
            {"Uncategorised": 10, "Food": 3},
        )
        only = self.result(categories=(Choice(None, "Uncategorised"),))
        self.assertEqual(self.points(only), {"Expenditures": 10})

    def test_a_long_tail_is_added_up(self):
        for number in range(15):
            category = self.create_category(name=f"C{number:02}")
            self.spend(str(100 - number), category=category)

        result = self.result(group_by=q.CATEGORY)
        self.assertEqual(len(result["labels"]), 13)
        self.assertEqual(self.points(result)["Other"], 88 + 87 + 86)
        pie = self.result(group_by=q.CATEGORY, chart=q.PIE, limit=3)
        self.assertEqual(pie["labels"], ["C00", "C01", "C02", "Other"])
        self.assertEqual(sum(self.points(pie).values()), sum(range(86, 101)))

    def test_top_three_shows_three(self):
        for number in range(5):
            category = self.create_category(name=f"C{number}")
            self.spend(str(100 - number), category=category)

        result = self.result(group_by=q.CATEGORY, limit=3)
        self.assertEqual(result["labels"], ["C0", "C1", "C2"])
        self.assertIn("Showing 3 of 5.", result["notes"])

    def test_a_pie_with_a_limit_still_shows_the_whole(self):
        for number in range(4):
            category = self.create_category(name=f"C{number}")
            self.spend(str(40 - number), category=category)

        result = self.result(group_by=q.CATEGORY, chart=q.PIE, limit=2)
        self.assertEqual(self.points(result), {"C0": 40, "C1": 39, "Other": 75})

    def test_a_table_shows_more_than_a_chart(self):
        for number in range(20):
            category = self.create_category(name=f"C{number}")
            self.spend(str(100 - number), category=category)

        result = self.result(group_by=q.CATEGORY, chart=q.TABLE)
        self.assertEqual(len(result["labels"]), 20)
        self.assertNotIn("Other", result["labels"])

    def test_split_groups_that_fit_have_no_note(self):
        self.spend("10")
        self.spend("4", category=self.fun)

        result = self.result(group_by=q.CATEGORY, split_by=q.ACCOUNT)
        self.assertEqual(result["labels"], ["Food", "Fun"])
        self.assertEqual(result["notes"], [])

    def test_split_groups_that_are_left_out_are_noted(self):
        for number in range(3):
            category = self.create_category(name=f"C{number}")
            self.spend(str(40 - number), category=category)

        result = self.result(group_by=q.CATEGORY, split_by=q.ACCOUNT, limit=2)
        self.assertEqual(result["labels"], ["C0", "C1"])
        self.assertIn("2", result["notes"][0])
        self.assertIn("3", result["notes"][0])

    def test_split_into_series(self):
        self.spend("10")
        self.spend("4", category=self.fun)
        self.spend("5", date(2026, 2, 2), category=self.fun)

        result = self.result(group_by=q.MONTH, split_by=q.CATEGORY, chart=q.STACKED_BAR)
        self.assertEqual([s["label"] for s in result["series"]], ["Food", "Fun"])
        self.assertEqual(list(self.points(result, 0).values()), [10, 0, 0])
        self.assertEqual(list(self.points(result, 1).values()), [4, 5, 0])
        self.assertEqual(result["columns"], ["Month", "Food", "Fun"])

    def test_more_series_than_fit_are_added_up(self):
        for number in range(8):
            category = self.create_category(name=f"C{number}")
            self.spend(str(100 - number), category=category)

        result = self.result(group_by=q.MONTH, split_by=q.CATEGORY)
        self.assertEqual(len(result["series"]), 7)
        self.assertEqual(self.points(result, 6)["Jan 2026"], 94 + 93)


class TagsAndTextsTestCase(RunTestCase):
    def setUp(self):
        super().setUp()
        self.lidl = self.create_tag(name="Lidl")
        self.home = self.create_tag(name="Home")
        self.spend("10", tags=[self.lidl, self.home])
        self.spend("5", tags=[self.home])
        self.spend("3", description="LIDL 1234 Sofia")
        self.spend("1")

    def choice(self, tag):
        return Choice(tag.pk, tag.name)

    def test_each_tag_counts_and_the_note_says_so(self):
        result = self.result(group_by=q.TAG)
        self.assertEqual(self.points(result), {"Home": 15, "Lidl": 10})
        self.assertIn("several tags", result["notes"][0])

    def test_more_tags_than_fit_are_not_added_up(self):
        for number in range(6):
            self.spend("20", tags=[self.create_tag(name=f"T{number}")])

        result = self.result(group_by=q.MONTH, split_by=q.TAG)
        labels = [series["label"] for series in result["series"]]
        self.assertEqual(len(labels), 6)
        self.assertNotIn("Other", labels)
        self.assertTrue(any("8" in note for note in result["notes"]))

    def test_a_transaction_with_two_chosen_tags_counts_once(self):
        tags = (self.choice(self.lidl), self.choice(self.home))
        self.assertEqual(self.points(self.result(tags=tags)), {"Expenditures": 15})

    def test_only_chosen_tags_are_shown(self):
        result = self.result(group_by=q.TAG, tags=(self.choice(self.lidl),))
        self.assertEqual(self.points(result), {"Lidl": 10})

    def test_a_text_is_looked_for_in_descriptions_and_tags(self):
        result = self.result(texts=("lidl",))
        self.assertEqual(self.points(result), {"Expenditures": 13})

    def test_amounts(self):
        result = self.result(min_amount=Decimal(3), max_amount=Decimal(5))
        self.assertEqual(self.points(result), {"Expenditures": 8})


class CompareTestCase(RunTestCase):
    def test_with_the_previous_year(self):
        self.spend("10")
        self.spend("4", date(2025, 1, 5))
        self.spend("2", date(2025, 2, 5))

        result = self.result(group_by=q.MONTH, compare=q.PREVIOUS_YEAR)
        self.assertEqual(list(self.points(result, 0).values()), [10, 0, 0])
        self.assertEqual(list(self.points(result, 1).values()), [4, 2, 0])
        self.assertEqual(result["series"][1]["label"], "01/01/2025 – 03/31/2025")

    def test_with_the_previous_period_includes_what_stopped(self):
        self.spend("10")
        self.spend("7", date(2025, 11, 5), category=self.fun)

        result = self.result(group_by=q.CATEGORY, compare=q.PREVIOUS_PERIOD)
        self.assertEqual(self.points(result, 0), {"Food": 10, "Fun": 0})
        self.assertEqual(self.points(result, 1), {"Food": 0, "Fun": 7})

    def test_periods_of_different_lengths_line_up(self):
        self.spend("10", date(2025, 3, 1))
        result = self.result(
            group_by=q.WEEK,
            start_date=date(2025, 3, 1),
            end_date=date(2025, 3, 31),
            compare=q.PREVIOUS_YEAR,
        )
        first, second = result["series"]
        self.assertEqual(len(first["data"]), len(second["data"]))


class CurrenciesTestCase(RunTestCase):
    def setUp(self):
        super().setUp()
        self.dollar = self.create_currency(name="Dollar", code="USD")
        self.wallet = self.create_account(name="Wallet", currency=self.dollar)
        self.spend("10")
        self.spend("20", account=self.wallet)

    def use_base(self):
        self.user.settings.base_currency = self.currency
        self.user.settings.save()

    def test_never_added_up_without_a_base_currency(self):
        results = self.results()
        self.assertEqual([result["unit"] for result in results], ["EUR", "USD"])
        self.assertIn("base currency", results[0]["notes"][0])

    def test_converted_into_the_base_currency(self):
        self.use_base()
        ExchangeRate.objects.create(
            author=self.user,
            from_currency=self.dollar,
            to_currency=self.currency,
            rate=Decimal("0.5"),
            date=date(2026, 1, 1),
        )
        result = self.result()
        self.assertEqual(self.points(result), {"Expenditures": 20})
        self.assertEqual(result["unit"], "EUR")
        self.assertIn("Converted into EUR", result["notes"][0])

    def test_a_missing_rate_is_named(self):
        self.use_base()
        result = self.result()
        self.assertEqual(self.points(result), {"Expenditures": 10})
        self.assertIn("USD", result["notes"][1])

    def test_one_foreign_currency_is_not_converted(self):
        self.use_base()
        account = Choice(self.wallet.pk, "Wallet")
        self.assertEqual(self.result(accounts=(account,))["unit"], "USD")


class TransactionsTestCase(RunTestCase):
    def test_the_largest_first(self):
        for amount in ("5", "50", "20"):
            self.spend(amount, description=f"Paid {amount}")
        self.earn("999")

        result = self.result(q.NET, group_by=q.TRANSACTION, limit=2)
        self.assertEqual(result["chart"], q.TABLE)
        self.assertEqual([row[1] for row in result["rows"]], ["Paid 50", "Paid 20"])
        self.assertEqual(
            result["rows"][0], ["01/10/2026", "Paid 50", "Food", "Cash", "50.00 EUR"]
        )

    def test_incomes(self):
        self.spend("5")
        self.earn("9")
        [row] = self.result(q.INCOME, group_by=q.TRANSACTION)["rows"]
        self.assertEqual(row[4], "9.00 EUR")
