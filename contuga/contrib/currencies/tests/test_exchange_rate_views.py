from datetime import date

from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from contuga.mixins import TestMixin

from ..models import ExchangeRate


class ExchangeRateViewsTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.dollar = self.create_currency(name="US Dollar", code="USD")
        self.client.force_login(self.user)

    def create_rate(self):
        return self.create_exchange_rate(
            self.dollar, self.euro, "0.92", date(2025, 11, 1)
        )

    def test_everyone_sees_the_same_rates(self):
        rate = self.create_rate()

        response = self.client.get(reverse("currencies:rates"))

        self.assertEqual(list(response.context["object_list"]), [rate])
        self.assertContains(response, "1 USD = 0.92 EUR")
        self.assertContains(response, "Choose a base currency in your settings.")

        self.client.force_login(self.create_user(email="richard.roe@example.com"))
        response = self.client.get(reverse("currencies:rates"))
        self.assertEqual(list(response.context["object_list"]), [rate])

    def test_list_in_bulgarian(self):
        self.create_rate()

        # override() restores the language that LocaleMiddleware switches to.
        with translation.override("bg"):
            response = self.client.get(reverse("currencies:rates"))

        self.assertContains(response, "Обменни курсове")
        self.assertContains(response, "Изберете основна валута в настройките си.")

    def test_list_requires_login(self):
        self.client.logout()

        response = self.client.get(reverse("currencies:rates"))

        self.assertEqual(response.status_code, 302)

    def test_rates_cannot_be_changed(self):
        rate = self.create_rate()
        url = reverse("currencies:rates")

        response = self.client.get(url)
        self.assertNotContains(response, "fa-pencil")
        self.assertNotContains(response, "fa-trash")
        self.assertNotContains(response, "Add exchange rate")
        self.assertNotContains(response, "Update from BNB")

        for path in ("new/", "fetch/", f"{rate.pk}/update/", f"{rate.pk}/delete/"):
            with self.subTest(path):
                self.assertEqual(self.client.post(url + path).status_code, 404)
        self.assertEqual(ExchangeRate.objects.get(), rate)
