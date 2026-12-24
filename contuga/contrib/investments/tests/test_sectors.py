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
from contuga.contrib.receipts.extractors import is_available
from contuga.mixins import TestMixin

from .. import constants, sectors, views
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

    def test_unquoted_numbers_are_accepted(self):
        with self.answering({"i0": 45}):
            suggestions = sectors.suggest(self.user, [self.acme])

        self.assertEqual(suggestions, {self.acme: constants.INFORMATION_TECHNOLOGY})

    def test_one_bad_answer_does_not_lose_the_others(self):
        with self.answering({"i0": "45", "i1": "tech"}):
            suggestions = sectors.suggest(self.user, [self.acme, self.fund])

        self.assertEqual(
            suggestions,
            {self.acme: constants.INFORMATION_TECHNOLOGY, self.fund: None},
        )

    def test_no_answers_are_refused(self):
        with self.answering({}):
            with self.assertRaises(ExtractionFailed):
                sectors.suggest(self.user, [self.acme, self.fund])

    def test_the_fake_provider_suggests_the_first_sector(self):
        suggestions = sectors.suggest(self.user, [self.acme])

        self.assertEqual(suggestions, {self.acme: constants.ENERGY})

    @override_settings(RECEIPT_EXTRACTOR_OVERRIDE=None)
    def test_not_configured(self):
        self.assertFalse(is_available(self.user))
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

        self.assertContains(response, "No AI provider is chosen in your settings")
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


class SectorsViewTestCase(SectorsTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        self.url = "/en/investments/sectors/"
        self.suggest_url = f"{self.url}suggest/"
        self.portfolio = self.create_portfolio()

    def formset(self, *rows):
        data = {"form-TOTAL_FORMS": len(rows), "form-INITIAL_FORMS": len(rows)}
        for index, (instrument, sector) in enumerate(rows):
            data[f"form-{index}-uuid"] = instrument.pk
            data[f"form-{index}-sector"] = sector
        return data

    def test_lists_only_instruments_without_a_sector_held_first(self):
        self.create_instrument("DONE", "Done", sector=constants.ENERGY)
        self.create_holding(instrument=self.fund)

        response = self.client.get(self.url)

        self.assertEqual(
            [form.instance for form in response.context["form"]],
            [self.fund, self.acme],
        )

    def test_suggestions_are_filled_in_but_not_saved(self):
        with self.answering({"i0": "45", "i1": "none"}) as get_extractor:
            response = self.client.post(self.suggest_url, {"page": 1}, follow=True)

        get_extractor.return_value.answer.assert_called_once()
        self.assertRedirects(response, f"{self.url}?page=1")
        self.assertContains(response, "Suggested 1 of 2 sectors.")
        values = [form["sector"].value() for form in response.context["form"]]
        self.assertEqual(values, [45, None])
        self.acme.refresh_from_db()
        self.assertIsNone(self.acme.sector)

    def test_saves_the_sectors(self):
        response = self.client.post(
            self.url, self.formset((self.acme, "45"), (self.fund, ""))
        )

        self.assertRedirects(response, "/en/investments/analytics/?tab=allocation")
        self.acme.refresh_from_db()
        self.fund.refresh_from_db()
        self.assertEqual(self.acme.sector, constants.INFORMATION_TECHNOLOGY)
        self.assertIsNone(self.fund.sector)

    def test_someone_elses_instrument_cannot_be_changed(self):
        other = self.create_user(email="jane@example.com")
        theirs = self.create_instrument("THEM", owner=other)

        self.client.post(self.url, self.formset((theirs, "45")))

        theirs.refresh_from_db()
        self.assertIsNone(theirs.sector)

    def test_suggests_for_the_chosen_page_only(self):
        for number in range(views.SECTORS_PER_PAGE):
            self.create_instrument(f"N{number}", f"New {number:02}")

        with mock.patch.object(sectors, "suggest", return_value={}) as suggest:
            response = self.client.post(self.suggest_url, {"page": 2})

        self.assertRedirects(response, f"{self.url}?page=2")
        self.assertEqual(len(suggest.call_args.args[1]), 2)

    @override_settings(RECEIPT_EXTRACTOR_OVERRIDE=None)
    def test_without_a_provider_the_form_still_works(self):
        response = self.client.get(self.url)
        self.assertNotContains(response, 'id="suggestSectors"')
        self.assertContains(response, 'id="sectorsForm"')

        response = self.client.post(self.suggest_url, follow=True)
        self.assertContains(response, "No AI provider is chosen")

    def test_nothing_missing(self):
        self.user.instruments.update(sector=constants.ENERGY)

        with self.answering({}) as get_extractor:
            response = self.client.post(self.suggest_url, follow=True)

        get_extractor.assert_not_called()
        self.assertContains(response, "Every instrument has a sector.")

    def test_the_allocation_tab_links_here_while_some_are_missing(self):
        self.create_holding(instrument=self.acme)
        url = "/en/investments/analytics/?tab=allocation"
        self.assertContains(self.client.get(url), 'id="missingSectors"')

        self.user.instruments.update(sector=constants.ENERGY)
        self.assertNotContains(self.client.get(url), 'id="missingSectors"')
