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
        self.dollar = self.create_currency(name="US Dollar", code="USD")
        self.pound = self.create_currency(name="Pound", code="GBP")
        self.user.settings.base_currency = self.euro
        self.user.settings.save()
        self.client.force_login(self.user)

    def fetch(self):
        return self.client.post(reverse("currencies:rate-fetch"), follow=True)

    def messages(self, response):
        return [str(message) for message in response.context["messages"]]

    def test_saves_todays_rates_for_the_user(self, download):
        download.return_value = EURO_CSV
        other_user = self.create_user(email="richard.roe@example.com")
        other_euro = self.create_currency(name="Euro", code="EUR", author=other_user)
        self.create_currency(name="US Dollar", code="USD", author=other_user)
        other_user.settings.base_currency = other_euro
        other_user.settings.save()

        response = self.fetch()

        self.assertRedirects(response, reverse("currencies:rates"))
        self.assertEqual(
            self.messages(response), ["Saved 2 exchange rates for 12/08/2026."]
        )
        self.assertEqual(
            set(ExchangeRate.objects.values_list("author", "from_currency")),
            {(self.user.pk, self.dollar.pk), (self.user.pk, self.pound.pk)},
        )
        self.assertEqual(
            set(ExchangeRate.objects.values_list("date", flat=True)),
            {date(2026, 12, 8)},
        )

    def test_message_in_bulgarian(self, download):
        download.return_value = EURO_CSV

        # override() restores the language that LocaleMiddleware switches to.
        with translation.override("bg"):
            response = self.client.post(reverse("currencies:rate-fetch"), follow=True)

        self.assertIn("Записани са 2 обменни курса за", self.messages(response)[0])
        self.assertContains(response, "Обновяване от БНБ")

    def test_already_up_to_date(self, download):
        download.return_value = EURO_CSV
        self.fetch()

        response = self.fetch()

        self.assertEqual(
            self.messages(response), ["You already have all the rates for 12/08/2026."]
        )
        self.assertEqual(ExchangeRate.objects.count(), 2)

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

    def test_needs_a_base_currency(self, download):
        self.user.settings.base_currency = None
        self.user.settings.save()

        response = self.fetch()

        download.assert_not_called()
        self.assertEqual(
            self.messages(response), ["Choose a base currency in your settings."]
        )

    def test_only_post(self, download):
        response = self.client.get(reverse("currencies:rate-fetch"))

        self.assertEqual(response.status_code, 405)
        download.assert_not_called()

    def test_button_needs_a_base_currency(self, download):
        response = self.client.get(reverse("currencies:rates"))
        self.assertContains(response, 'id="fetchRatesForm"')

        self.user.settings.base_currency = None
        self.user.settings.save()

        response = self.client.get(reverse("currencies:rates"))
        self.assertNotContains(response, 'id="fetchRatesForm"')
