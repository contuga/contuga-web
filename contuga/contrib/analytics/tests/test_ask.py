import json
from datetime import date
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from contuga.contrib.ai.exceptions import ExtractionFailed, NotConfigured
from contuga.mixins import TestMixin

from ..ask import prompts
from ..ask import query as q
from ..ask import services, text
from ..management.commands import try_questions


def answer(*queries, cannot_answer=""):
    return json.dumps({"queries": queries, "cannot_answer": cannot_answer})


def provider(text):
    return mock.Mock(**{"answer.return_value": text})


class AskTestCase(TestCase, TestMixin):
    def setUp(self):
        cache.clear()
        self.user = self.create_user()
        self.currency = self.create_currency(code="EUR")
        self.account = self.create_account(name="Wallet")
        self.category = self.create_category(name="Books")
        self.create_expenditure(
            amount=Decimal("120"), category=self.category, description="Secret shop"
        )
        self.enable()
        self.client.force_login(self.user)
        self.url = reverse("analytics:ask")

    def enable(self, enabled=True):
        self.user.settings.analytics_ai = enabled
        self.user.settings.save()

    def answering(self, text):
        return mock.patch.object(services, "get_provider", return_value=provider(text))

    def post(self, question="How much did I spend?"):
        return self.client.post(self.url, {"question": question})


class AskViewTestCase(AskTestCase):
    def test_answers_with_calculated_results(self):
        query = {"title": "By category", "measure": "spending", "group_by": "category"}
        with self.answering(answer(query)):
            response = self.post()

        [shown] = response.json()["answers"]
        self.assertEqual(shown["title"], "By category")
        self.assertIn("Expenditures by category", shown["understood"])
        [result] = shown["results"]
        self.assertEqual(result["labels"], ["Books"])
        self.assertEqual(result["series"][0]["data"], ["120.00"])
        self.assertFalse(result["compared"])

    def test_an_answer_per_query(self):
        with self.answering(answer({"measure": "spending"}, {"measure": "income"})):
            self.assertEqual(len(self.post().json()["answers"]), 2)

    def test_the_comparison_names_both_periods(self):
        query = {
            "measure": "spending",
            "start_date": "2025-01-01",
            "end_date": "2025-12-31",
            "compare": "previous_year",
        }
        with self.answering(answer(query)):
            [shown] = self.post().json()["answers"]
        self.assertIn("2024", shown["understood"])

    def test_sends_names_but_no_transactions(self):
        with self.answering(answer({"measure": "spending"})) as get_provider:
            self.post("What about  books?")

        [call] = get_provider.return_value.answer.call_args_list
        system, prompt, _schema, _name = call.args
        self.assertIn("Books", prompt)
        self.assertIn("Wallet", prompt)
        self.assertIn("What about books?", prompt)
        self.assertNotIn("Secret", system + prompt)
        self.assertNotIn("120", prompt)

    def test_questions_that_cannot_be_answered(self):
        with self.answering(answer(cannot_answer="I can't predict prices.")):
            response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"answers": [], "message": "I can't predict prices."}
        )

    def test_unusable_answers_and_provider_errors(self):
        with self.answering(answer({"measure": "drop table"})):
            self.assertEqual(self.post().status_code, 502)
        with mock.patch.object(
            services, "get_provider", side_effect=ExtractionFailed("Broken.")
        ):
            response = self.post()
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["message"], "Broken.")

    def test_empty_and_long_questions_are_not_sent(self):
        with self.answering(answer({"measure": "spending"})) as get_provider:
            self.assertEqual(self.post("  ").status_code, 400)
            self.assertEqual(self.post("a" * 501).status_code, 400)
        get_provider.assert_not_called()

    def test_nothing_is_sent_when_it_is_off(self):
        self.enable(False)
        with self.answering(answer({"measure": "spending"})) as get_provider:
            self.assertEqual(self.post().status_code, 404)
        get_provider.assert_not_called()

    @override_settings(ASK_RATE_LIMIT=(1, 60))
    def test_rate_limited(self):
        with self.answering(answer({"measure": "spending"})):
            self.assertEqual(self.post().status_code, 200)
            self.assertEqual(self.post().status_code, 429)

    def test_only_posts_from_a_signed_in_user(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        self.assertEqual(self.post().status_code, 302)


class AskTextTestCase(AskTestCase):
    def ask(self, **query):
        with self.answering(answer({"measure": "spending", **query})):
            return self.post().json()

    def write(self, figures, written):
        self.provider = provider(json.dumps({"text": written}))
        with mock.patch.object(text, "get_provider", return_value=self.provider):
            return self.client.post(reverse("analytics:ask-text"), {"figures": figures})

    def test_describes_the_answer(self):
        figures = self.ask(group_by="category")["figures"]
        response = self.write(figures, "You spent 120 EUR,\n all on Books (100%).")

        self.assertEqual(
            response.json(), {"text": "You spent 120 EUR, all on Books (100%)."}
        )

    def test_sends_totals_and_tags_but_no_descriptions(self):
        tag = self.create_tag(name="Bookshop")
        self.create_expenditure(
            amount=Decimal("30"), description="Secret note"
        ).tags.add(tag)
        self.write(self.ask(group_by="tag")["figures"], "Fine.")

        prompt = self.provider.answer.call_args.args[1]
        self.assertIn("Bookshop", prompt)
        self.assertIn("30.00", prompt)
        self.assertNotIn("Secret", prompt)

    def test_single_transactions_are_never_sent(self):
        response = self.ask(group_by="transaction")
        self.assertTrue(response["answers"][0]["results"])
        self.assertEqual(response["figures"], "")

    def test_nothing_to_describe(self):
        response = self.ask(start_date="2020-01-01", end_date="2020-01-31")
        self.assertEqual(response["figures"], "")

    def test_leaves_out_a_text_with_invented_numbers(self):
        response = self.write(self.ask()["figures"], "You spent 135 EUR.")
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("text", response.json())

    def test_only_describes_the_users_own_recent_figures(self):
        figures = self.ask()["figures"]
        self.assertEqual(self.write(figures + "x", "Fine.").status_code, 400)
        self.assertEqual(self.write("", "Fine.").status_code, 400)
        with mock.patch.object(text, "MAX_AGE", -1):
            self.assertEqual(self.write(figures, "Fine.").status_code, 400)

        other = self.create_user(email="other@example.com")
        other.settings.analytics_ai = True
        other.settings.save()
        self.client.force_login(other)
        self.assertEqual(self.write(figures, "Fine.").status_code, 400)
        self.provider.answer.assert_not_called()

    def test_off_empty_and_rate_limited(self):
        figures = self.ask()["figures"]
        self.assertEqual(self.write(figures, " ").status_code, 502)
        cache.clear()
        with override_settings(ASK_RATE_LIMIT=(1, 60)):
            self.assertEqual(self.write(figures, "Fine.").status_code, 200)
            self.assertEqual(self.write(figures, "Fine.").status_code, 429)
        self.enable(False)
        self.assertEqual(self.write(figures, "Fine.").status_code, 404)


class FiguresTestCase(SimpleTestCase):
    def query(self, **values):
        dates = {"start_date": date(2025, 1, 1), "end_date": date(2025, 2, 28)}
        return q.Query(**{"measure": q.SPENDING, **dates, **values})

    def result(self, *series, **values):
        return {
            "unit": "EUR",
            "labels": ["A", "B"],
            "series": [
                {"label": f"s{index}", "data": data}
                for index, data in enumerate(series)
            ],
            "columns": ["Category"],
            "notes": [],
            "compared": False,
            "adds_up": True,
            **values,
        }

    def test_works_out_shares_and_totals(self):
        described = text.describe_result(
            self.query(group_by=q.CATEGORY), self.result(["75.00", "25.00"])
        )
        self.assertEqual(described["totals"], {"s0": "100.00"})
        self.assertEqual(
            [row["share_percent"] for row in described["rows"]], ["75.0", "25.0"]
        )

    def test_works_out_changes(self):
        described = text.describe_result(
            self.query(group_by=q.CATEGORY, compare=q.PREVIOUS_YEAR),
            self.result(["75.00", "25.00"], ["50.00", "0.00"], compared=True),
        )
        self.assertEqual(
            [row["change_percent"] for row in described["rows"]], ["50.0", None]
        )
        self.assertEqual(described["total_change_percent"], "100.0")

    def test_works_out_the_average_over_time(self):
        described = text.describe_result(
            self.query(group_by=q.MONTH), self.result(["75.00", "25.00"])
        )
        self.assertEqual(described["average_per_row"], "50.00")

    def test_names_the_compared_period(self):
        described = text.figures(
            self.query(compare=q.PREVIOUS_YEAR), "Expenditures", []
        )
        self.assertEqual(described["compared_period"], ["2024-01-01", "2024-02-28"])

    def test_no_totals_for_what_does_not_add_up(self):
        described = text.describe_result(
            self.query(group_by=q.TAG), self.result(["75.00", None], adds_up=False)
        )
        self.assertEqual(described["totals"], {})
        self.assertNotIn("share_percent", described["rows"][0])

    def test_numbers_have_to_be_among_the_figures(self):
        data = {
            "analyses": [
                {
                    "period": ["2025-01-01", "2025-02-28"],
                    "results": [{"rows": [{"v": "1234.56"}, {"v": "-17.8"}]}],
                }
            ]
        }
        for fine in (
            "1,234.56",
            "1 234,56",
            "1\u00a0234,56",
            "1.234,56",
            "1235",
            "1,235",
            "about 1,200",
            "17.8%",
            "18%",
            "28.02.2025",
            "both of the 2",
        ):
            self.assertEqual(text.invented_numbers(fine, data), [], fine)
        for invented in ("1,300", "1234.99", "16%", "2024", "1,2345", "1000"):
            self.assertTrue(text.invented_numbers(invented, data), invented)


class AskTabTestCase(AskTestCase):
    def get(self):
        return self.client.get(reverse("analytics:list"), {"tab": "ask"})

    def test_shows_the_form_without_filters(self):
        response = self.get()
        self.assertContains(response, 'id="askForm"')
        self.assertNotContains(response, 'id="filterForm"')
        self.assertNotContains(response, 'id="askDisabled"')

    def test_links_to_the_settings_until_it_is_set_up(self):
        with override_settings(RECEIPT_EXTRACTOR_OVERRIDE=None):
            self.assertContains(self.get(), 'id="askDisabled"')
        self.enable(False)
        response = self.get()
        self.assertContains(response, 'id="askDisabled"')
        self.assertContains(response, reverse("settings:update"))
        self.assertNotContains(response, 'id="askForm"')


class PromptTestCase(TestCase):
    def test_explains_every_key_and_value(self):
        for name, schema in q.QUERY_PROPERTIES.items():
            self.assertIn(f'"{name}"', prompts.SYSTEM_PROMPT)
            for value in schema.get("enum", []):
                self.assertIn(f'"{value}"', prompts.SYSTEM_PROMPT)

    def test_gives_the_date_and_language(self):
        with translation.override("bg"):
            prompt = prompts.build_prompt(
                "Колко?", try_questions.CHOICES, date(2026, 12, 24)
            )
        self.assertIn("2026-12-24", prompt)
        self.assertIn("Bulgarian", prompt)
        self.assertIn("Колко?", prompt)


class TryQuestionsTestCase(TestCase, TestMixin):
    def run_with(self, text):
        output = StringIO()
        with mock.patch.object(
            try_questions, "get_provider", return_value=provider(text)
        ):
            call_command("try_questions", user=self.create_user().email, stdout=output)
        return output.getvalue()

    def test_counts_what_was_understood(self):
        refused = sum(expected is None for _q, expected in try_questions.QUESTIONS)
        self.assertIn(f"{refused} of ", self.run_with(answer(cannot_answer="No.")))

    def test_shows_what_was_misunderstood(self):
        output = self.run_with(answer({"measure": "income"}))
        self.assertIn("FAIL How much did I spend this year?", output)
        self.assertIn("measure: income", output)

    def test_unexpected_filters_and_languages_are_misunderstandings(self):
        output = self.run_with(
            answer({"measure": "spending", "title": "Total", "categories": ["c1"]})
        )
        self.assertIn("categories: ['Eating out']", output)
        self.assertIn("title: Total", output)

    def test_a_provider_that_is_not_set_up(self):
        error = NotConfigured("Add a key first.")
        with mock.patch.object(try_questions, "get_provider", side_effect=error):
            with self.assertRaisesMessage(CommandError, "Add a key first."):
                call_command("try_questions", user=self.create_user().email)

    def test_refusals_are_shown(self):
        self.assertIn("refused: No.", self.run_with(answer(cannot_answer="No.")))

    def test_unusable_answers_are_shown(self):
        self.assertIn("error: ", self.run_with("not json"))

    def test_unknown_user(self):
        with self.assertRaises(CommandError):
            call_command("try_questions", user="nobody@example.com")
