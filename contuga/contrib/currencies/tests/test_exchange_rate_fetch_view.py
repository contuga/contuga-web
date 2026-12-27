from datetime import date
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from contuga.mixins import TestMixin

from .. import bnb
from ..models import ExchangeRate
from .test_bnb import EURO_CSV


@mock.patch("contuga.contrib.currencies.bnb.download")
class ExchangeRateFetchViewTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.user.settings.base_currency = self.euro
        self.user.settings.save()
        self.client.force_login(self.user)

    def fetch(self):
        return self.client.post(reverse("currencies:rate-fetch"), follow=True)

    def messages(self, response):
        return [str(message) for message in response.context["messages"]]

    def test_saves_everything_bnb_lists(self, download):
        download.return_value = EURO_CSV
        # No base currency is needed.
        self.user.settings.base_currency = None
        self.user.settings.save()

        response = self.fetch()

        self.assertRedirects(response, reverse("currencies:rates"))
        self.assertContains(response, 'id="fetchRatesForm"')
        self.assertEqual(
            self.messages(response), ["Saved 5 exchange rates for 12/08/2026."]
        )
        self.assertEqual(
            set(ExchangeRate.objects.values_list("code", "date")),
            {(code, date(2026, 12, 8)) for code in ("USD", "JPY", "GBP", "IDR", "BGN")},
        )

    def test_message_in_bulgarian(self, download):
        download.return_value = EURO_CSV

        # override() restores the language that LocaleMiddleware switches to.
        with translation.override("bg"):
            response = self.client.post(reverse("currencies:rate-fetch"), follow=True)

        self.assertIn("Записани са 5 обменни курса за", self.messages(response)[0])
        self.assertContains(response, "Обновяване от БНБ")

    def test_already_up_to_date(self, download):
        download.return_value = EURO_CSV
        self.fetch()

        response = self.fetch()

        self.assertEqual(
            self.messages(response), ["You already have all the rates for 12/08/2026."]
        )
        self.assertEqual(ExchangeRate.objects.count(), 5)

    def test_nothing_published(self, download):
        download.return_value = ""

        response = self.fetch()

        self.assertIn("hasn't published rates for today", self.messages(response)[0])

    def test_bnb_unreachable(self, download):
        download.side_effect = bnb.BNBError("Couldn't reach BNB: timed out")

        response = self.fetch()

        self.assertEqual(
            self.messages(response),
            [
                "Couldn't get the rates from the Bulgarian National Bank. Try again later."
            ],
        )

    def test_only_post(self, download):
        response = self.client.get(reverse("currencies:rate-fetch"))

        self.assertEqual(response.status_code, 405)
        download.assert_not_called()
