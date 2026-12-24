import json
from datetime import date
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from contuga.contrib.receipts.exceptions import ExtractionFailed
from contuga.mixins import TestMixin

from .. import summary, utils

PERIOD = {"start_date": date(2025, 3, 1), "end_date": date(2025, 3, 31)}


class SummaryTestCase(TestCase, TestMixin):
    def setUp(self):
        cache.clear()
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account(name="Secret account")
        self.category = self.create_category(name="Groceries")
        self.create_expenditure(
            amount=Decimal("120"),
            date=date(2025, 3, 5),
            category=self.category,
            description="Secret shop",
        )
        self.create_expenditure(
            amount=Decimal("100"), date=date(2025, 2, 5), category=self.category
        )
        self.create_income(amount=Decimal("500"), date=date(2025, 3, 1))
        self.enable()
        self.client.force_login(self.user)
        self.url = reverse("analytics:summary")

    def enable(self, enabled=True):
        self.user.settings.analytics_summary = enabled
        self.user.settings.save()

    def answering(self, text):
        extractor = mock.Mock()
        extractor.answer.return_value = json.dumps({"summary": text})
        return mock.patch.object(summary, "get_extractor", return_value=extractor)

    def post(self, **data):
        return self.client.post(self.url, {**PERIOD, "report_unit": "months", **data})


class FiguresTestCase(SummaryTestCase):
    def test_compares_with_the_previous_period(self):
        figures = summary.build_figures(
            self.user, utils.generate_overview(user=self.user, **PERIOD)
        )

        self.assertEqual(figures["period"], ["2025-03-01", "2025-03-31"])
        [currency] = figures["currencies"]
        self.assertEqual(Decimal(currency["income"]), 500)
        self.assertIsNone(currency["income_change_percent"])
        self.assertEqual(currency["spending_change_percent"], "20.0")
        [category] = currency["largest_spending_categories"]
        self.assertEqual(category["name"], "Groceries")
        self.assertEqual(Decimal(category["previous_amount"]), 100)
        self.assertEqual(category["change_percent"], "20.0")

    def test_sends_no_transactions_or_accounts(self):
        with self.answering("Fine.") as get_extractor:
            self.post()

        _system, prompt, _schema, _name = get_extractor.return_value.answer.call_args[0]
        self.assertIn("Groceries", prompt)
        self.assertNotIn("Secret", prompt)

    def test_the_language_is_the_interface_language(self):
        with translation.override("bg"):
            self.assertIn("Bulgarian", summary.build_prompt({}))


class SummaryViewTestCase(SummaryTestCase):
    def test_returns_the_text(self):
        with self.answering("You spent \n more."):
            response = self.post()

        self.assertEqual(response.json(), {"summary": "You spent more."})

    def test_off_by_default(self):
        self.assertFalse(
            self.create_user(email="new@example.com").settings.analytics_summary
        )

    def test_nothing_is_sent_when_it_is_off(self):
        self.enable(False)
        with self.answering("Fine.") as get_extractor:
            response = self.post()

        self.assertEqual(response.status_code, 404)
        get_extractor.assert_not_called()

    def test_opening_the_page_only_shows_the_button(self):
        with self.answering("Fine.") as get_extractor:
            response = self.client.get(reverse("analytics:list"), PERIOD)
        self.assertContains(response, 'id="summaryForm"')
        self.assertContains(response, 'name="start_date" value="2025-03-01"')
        get_extractor.assert_not_called()

        response = self.client.get(
            reverse("analytics:list"), {**PERIOD, "tab": "spending"}
        )
        self.assertNotContains(response, 'id="summaryForm"')

    def test_the_button_needs_the_setting_and_a_provider(self):
        with override_settings(RECEIPT_EXTRACTOR_OVERRIDE=None):
            response = self.client.get(reverse("analytics:list"), PERIOD)
            self.assertNotContains(response, 'id="summaryForm"')
        self.enable(False)
        response = self.client.get(reverse("analytics:list"), PERIOD)
        self.assertNotContains(response, 'id="summaryForm"')

    def test_provider_errors(self):
        with mock.patch.object(
            summary, "get_extractor", side_effect=ExtractionFailed("Broken.")
        ):
            response = self.post()

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["message"], "Broken.")

    def test_an_empty_answer_is_an_error(self):
        with self.answering("  "):
            self.assertEqual(self.post().status_code, 502)

    @override_settings(RECEIPT_RATE_LIMIT=(1, 60))
    def test_rate_limited(self):
        with self.answering("Fine."):
            self.assertEqual(self.post().status_code, 200)
            self.assertEqual(self.post().status_code, 429)

    def test_invalid_filters_and_empty_periods(self):
        self.assertEqual(self.post(end_date="2025-02-01").status_code, 400)
        response = self.post(start_date="2020-01-01", end_date="2020-01-31")
        self.assertEqual(response.status_code, 400)

    def test_only_posts_from_a_signed_in_user(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        self.assertEqual(self.post().status_code, 302)
