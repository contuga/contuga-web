import json
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import translation

from contuga.contrib.receipts.exceptions import (
    ExtractionFailed,
    NotConfigured,
    RateLimited,
)
from contuga.mixins import TestMixin

from .. import constants, sectors
from .utils import InvestmentsMixin


class SectorsTestCase(TestCase, TestMixin, InvestmentsMixin):
    def setUp(self):
        cache.clear()
        self.user = self.create_user()
        self.acme = self.create_instrument("ACME_US_EQ", "Acme Corp")
        self.acme.isin = "US0000000001"
        self.acme.save()
        self.fund = self.create_instrument("FUND", "World <fund>")

    def answering(self, answer):
        extractor = mock.Mock()
        extractor.answer.return_value = json.dumps(answer)
        return mock.patch.object(sectors, "get_extractor", return_value=extractor)


class PromptTestCase(SectorsTestCase):
    def test_lists_the_instruments_and_the_sectors_in_english(self):
        with translation.override("bg"):
            prompt = sectors.build_prompt([self.acme, self.fund])

        self.assertIn("45: Information technology", prompt)
        self.assertIn("i0: Acme Corp (ACME_US_EQ, US0000000001)", prompt)
        self.assertIn("i1: World fund (FUND)", prompt)
        self.assertEqual(prompt.count("</instruments>"), 1)

    def test_every_instrument_must_be_answered(self):
        schema = sectors.build_schema(2)

        self.assertEqual(schema["required"], ["i0", "i1"])
        self.assertIn(sectors.NONE, schema["properties"]["i1"]["enum"])
        self.assertIn("60", schema["properties"]["i0"]["enum"])


class SuggestTestCase(SectorsTestCase):
    def test_maps_answers_to_instruments(self):
        with self.answering({"i0": "45", "i1": "none"}) as get_extractor:
            suggestions = sectors.suggest(self.user, [self.acme, self.fund])

        self.assertEqual(
            suggestions,
            {self.acme: constants.INFORMATION_TECHNOLOGY, self.fund: None},
        )
        system, text, schema, name = get_extractor.return_value.answer.call_args.args
        self.assertEqual(system, sectors.SYSTEM_PROMPT)
        self.assertIn("Acme Corp", text)
        self.assertEqual(name, "sectors")

    def test_an_unknown_sector_is_refused(self):
        with self.answering({"i0": "99"}):
            with self.assertRaises(ExtractionFailed):
                sectors.suggest(self.user, [self.acme])

    def test_the_fake_provider_suggests_the_first_sector(self):
        suggestions = sectors.suggest(self.user, [self.acme])

        self.assertEqual(suggestions, {self.acme: constants.ENERGY})

    @override_settings(RECEIPT_EXTRACTOR_OVERRIDE=None)
    def test_not_configured(self):
        self.assertFalse(sectors.available(self.user))
        with self.assertRaises(NotConfigured):
            sectors.suggest(self.user, [self.acme])

    @override_settings(RECEIPT_RATE_LIMIT=(1, 60))
    def test_rate_limited(self):
        sectors.suggest(self.user, [self.acme])

        with self.assertRaises(RateLimited):
            sectors.suggest(self.user, [self.acme])


class SuggestViewTestCase(SectorsTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        self.url = f"/en/investments/instruments/{self.acme.pk}/suggest-sector/"

    def test_redirects_with_the_suggestion_to_save(self):
        with self.answering({"i0": "45"}):
            response = self.client.post(self.url, follow=True)

        self.assertRedirects(response, f"{self.acme.get_absolute_url()}?sector=45")
        self.assertContains(response, "Suggested sector: Information technology.")
        self.assertEqual(response.context["form"]["sector"].value(), 45)
        self.acme.refresh_from_db()
        self.assertIsNone(self.acme.sector)

    def test_no_sector_fits(self):
        with self.answering({"i0": "none"}):
            response = self.client.post(self.url, follow=True)

        self.assertRedirects(response, self.acme.get_absolute_url())
        self.assertContains(response, "No sector fits this instrument.")

    @override_settings(RECEIPT_EXTRACTOR_OVERRIDE=None)
    def test_errors_are_shown_and_the_button_hidden(self):
        response = self.client.post(self.url, follow=True)

        self.assertContains(response, "not enabled in your settings")
        self.assertNotContains(response, 'id="suggestSector"')

    def test_the_button_shows_when_configured(self):
        response = self.client.get(self.acme.get_absolute_url())

        self.assertContains(response, 'id="suggestSector"')

    def test_a_bad_sector_in_the_address_is_ignored(self):
        response = self.client.get(f"{self.acme.get_absolute_url()}?sector=99")

        self.assertIsNone(response.context["form"]["sector"].value())

    def test_someone_elses_instrument_is_not_found(self):
        other = self.create_user(email="jane@example.com")
        theirs = self.create_instrument("THEM", owner=other)

        response = self.client.post(
            f"/en/investments/instruments/{theirs.pk}/suggest-sector/"
        )

        self.assertEqual(response.status_code, 404)

    def test_only_posts(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
