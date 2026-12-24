import json
from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.utils import translation

from contuga.contrib.ai.exceptions import ExtractionFailed
from contuga.mixins import TestMixin

from ..ask import query as q
from ..ask.labels import describe

TODAY = date(2026, 12, 24)


class QueryTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.user.categories.all().delete()  # The default ones.
        self.currency = self.create_currency()
        self.account = self.create_account(name="Cash")
        self.food = self.create_category(name="Food")
        self.tag = self.create_tag(name="Lidl")
        other = self.create_user(email="jane@example.com")
        self.create_category(name="Not mine", author=other)
        self.choices = q.Choices.for_user(self.user)

    def parse(self, *queries, **answer):
        text = json.dumps({"cannot_answer": "", "queries": queries, **answer})
        return q.parse(text, self.choices, TODAY)

    def build(self, **data):
        [query] = self.parse({"measure": "spending", **data})
        return query

    def refused(self, **data):
        with self.assertRaises(ExtractionFailed):
            self.build(**data)


class ParseTestCase(QueryTestCase):
    def test_the_choices_are_the_users_own(self):
        self.assertEqual(
            self.choices.names(),
            {
                "categories": {"c0": "Uncategorised", "c1": "Food"},
                "tags": {"t1": "Lidl"},
                "accounts": {"a1": "Cash"},
            },
        )

    def test_a_full_query(self):
        query = self.build(
            title=" Food  by month ",
            group_by="month",
            split_by="account",
            categories=["c1", "c1"],
            tags=["t1"],
            accounts=["a1"],
            texts=[" wine ", "", "вино"],
            min_amount=5,
            max_amount=0,
            start_date="2026-01-01",
            end_date="2026-06-30",
            chart="stacked_bar",
        )

        self.assertEqual(query.title, "Food by month")
        self.assertEqual([choice.pk for choice in query.categories], [self.food.pk])
        self.assertEqual([choice.pk for choice in query.tags], [self.tag.pk])
        self.assertEqual([choice.pk for choice in query.accounts], [self.account.pk])
        self.assertEqual(query.texts, ("wine", "вино"))
        self.assertEqual(query.min_amount, Decimal(5))
        self.assertIsNone(query.max_amount)
        self.assertEqual(query.start_date, date(2026, 1, 1))
        self.assertEqual(query.end_date, date(2026, 6, 30))
        self.assertEqual(query.chart, q.STACKED_BAR)

    def test_missing_keys_get_defaults(self):
        query = self.build()

        self.assertEqual(query.chart, q.FIGURE)
        self.assertEqual(query.start_date, date(2026, 1, 1))
        self.assertEqual(query.end_date, TODAY)

    def test_unusable_answers_are_refused(self):
        for data in (
            {"measure": "password"},
            {"group_by": "author"},
            {"categories": ["c9"]},
            {"categories": [str(self.food.pk)]},
            {"tags": ["c1"]},
            {"start_date": "last May"},
            {"start_date": "2026-06-01", "end_date": "2026-05-01"},
            {"limit": "ten"},
            {"min_amount": float("inf")},
            {"texts": "Lidl"},
        ):
            with self.subTest(data=data):
                self.refused(**data)
        for queries in (["sql"], "sql"):
            with self.subTest(queries=queries), self.assertRaises(ExtractionFailed):
                self.parse(queries=queries)

    def test_dates_stay_in_range(self):
        query = self.build(start_date="1990-01-01", end_date="2030-01-01")
        self.assertEqual(query.start_date, date(2019, 1, 1))
        self.assertEqual(query.end_date, TODAY)

        with self.assertRaisesMessage(q.CannotAnswer, "in the future"):
            self.build(start_date="2027-01-01", end_date="2027-02-01")

    def test_cannot_answer(self):
        with self.assertRaisesMessage(q.CannotAnswer, "No forecasts."):
            self.parse(cannot_answer=" No \n forecasts. ")
        with self.assertRaisesMessage(q.CannotAnswer, "can't be answered"):
            self.parse()

    def test_at_most_three_queries(self):
        self.assertEqual(len(self.parse(*[{"measure": "income"}] * 5)), 3)


class NormalizeTestCase(QueryTestCase):
    def chart(self, **data):
        return self.build(**data).chart

    def test_charts_that_do_not_fit_are_replaced(self):
        self.assertEqual(self.chart(chart="pie", group_by="category"), q.PIE)
        self.assertEqual(self.chart(chart="pie", group_by="month"), q.BAR)
        self.assertEqual(self.chart(chart="pie", group_by="tag"), q.BAR)
        self.assertEqual(
            self.chart(chart="pie", group_by="category", measure="net"), q.BAR
        )
        self.assertEqual(
            self.chart(chart="pie", group_by="category", compare="previous_year"),
            q.BAR,
        )
        self.assertEqual(self.chart(chart="line", group_by="category"), q.BAR)
        self.assertEqual(self.chart(chart="line", group_by="month"), q.LINE)
        self.assertEqual(self.chart(chart="stacked_bar", group_by="month"), q.BAR)
        self.assertEqual(
            self.chart(chart="stacked_bar", group_by="month", split_by="tag"), q.BAR
        )
        self.assertEqual(self.chart(chart="figure", group_by="month"), q.BAR)
        self.assertEqual(self.chart(chart="bar"), q.FIGURE)
        self.assertEqual(self.chart(chart="bar", group_by="transaction"), q.TABLE)

    def test_long_periods_use_longer_steps(self):
        self.assertEqual(
            self.build(group_by="day", start_date="2026-12-01").group_by, q.DAY
        )
        self.assertEqual(
            self.build(group_by="day", start_date="2026-06-01").group_by, q.WEEK
        )
        self.assertEqual(
            self.build(group_by="day", start_date="2024-01-01").group_by, q.MONTH
        )

    def test_a_split_without_a_group_or_equal_to_it(self):
        query = self.build(split_by="category")
        self.assertEqual((query.group_by, query.split_by), (q.CATEGORY, q.NONE))
        query = self.build(group_by="tag", split_by="tag")
        self.assertEqual((query.group_by, query.split_by), (q.TAG, q.NONE))

    def test_texts_that_repeat_a_chosen_tag_are_dropped(self):
        self.assertEqual(self.build(tags=["t1"], texts=["LIDL", "Лидл"]).texts, ())
        self.assertEqual(self.build(tags=["t1"], texts=["wine"]).texts, ("wine",))
        self.assertEqual(self.build(texts=["Lidl"]).texts, ("Lidl",))

    def test_a_comparison_replaces_a_split(self):
        query = self.build(
            group_by="month", split_by="category", compare="previous_year"
        )
        self.assertEqual(query.split_by, q.NONE)


class DescribeTestCase(QueryTestCase):
    def test_names_everything_that_was_applied(self):
        query = self.build(
            group_by="month",
            split_by="account",
            categories=["c1"],
            texts=["Lidl"],
            min_amount=5,
            start_date="2026-01-01",
        )

        self.assertEqual(
            describe(query),
            "Expenditures by month and account · Food · description or tag "
            "contains “Lidl” · at least 5 · 01/01/2026 – 12/24/2026",
        )

    def test_the_largest_amount(self):
        self.assertIn("at most 50", describe(self.build(max_amount=50)))

    def test_a_comparison(self):
        text = describe(
            self.build(start_date="2026-01-01"), (date(2025, 1, 1), date(2025, 12, 24))
        )
        self.assertIn("compared with 01/01/2025 – 12/24/2025", text)

    def test_every_combination_has_a_name(self):
        for language in ("en", "bg"):
            for measure in q.MEASURES:
                for group in q.GROUPS:
                    with translation.override(language):
                        query = self.build(measure=measure, group_by=group)
                        self.assertTrue(describe(query))
