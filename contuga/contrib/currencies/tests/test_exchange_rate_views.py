from datetime import date
from decimal import Decimal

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

    def create_rate(self, author=None, **kwargs):
        return ExchangeRate.objects.create(
            author=author or self.user,
            from_currency=kwargs.get("from_currency", self.dollar),
            to_currency=kwargs.get("to_currency", self.euro),
            rate=Decimal("0.92"),
            date=date(2025, 11, 1),
        )

    def test_list(self):
        rate = self.create_rate()
        other_user = self.create_user(email="richard.roe@example.com")
        self.create_rate(
            author=other_user,
            from_currency=self.create_currency(author=other_user),
            to_currency=self.create_currency(name="Euro", author=other_user),
        )

        response = self.client.get(reverse("currencies:rates"))

        self.assertEqual(list(response.context["object_list"]), [rate])
        self.assertContains(response, "1 USD")
        self.assertContains(response, "= 0.92")
        self.assertContains(response, "Choose a base currency in your settings.")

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

    def test_create(self):
        response = self.client.post(
            reverse("currencies:rate-create"),
            {
                "from_currency": self.dollar.pk,
                "to_currency": self.euro.pk,
                "rate": "0.92",
                "date": "11/01/2025",
            },
        )

        self.assertRedirects(response, reverse("currencies:rates"))
        rate = ExchangeRate.objects.get()
        self.assertEqual(
            (rate.author, rate.from_currency, rate.to_currency, rate.rate, rate.date),
            (self.user, self.dollar, self.euro, Decimal("0.92"), date(2025, 11, 1)),
        )

    def test_create_rejects_the_same_currency_twice(self):
        response = self.client.post(
            reverse("currencies:rate-create"),
            {
                "from_currency": self.euro.pk,
                "to_currency": self.euro.pk,
                "rate": "1",
                "date": "11/01/2025",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("to_currency", response.context["form"].errors)
        self.assertFalse(ExchangeRate.objects.exists())

    def test_create_offers_only_own_currencies(self):
        other_user = self.create_user(email="richard.roe@example.com")
        other_currency = self.create_currency(author=other_user)

        form = self.client.get(reverse("currencies:rate-create")).context["form"]

        for field in ("from_currency", "to_currency"):
            self.assertIn(self.euro, form.fields[field].queryset)
            self.assertNotIn(other_currency, form.fields[field].queryset)

    def test_date_uses_a_date_picker(self):
        rate = self.create_rate()

        response = self.client.get(reverse("currencies:rate-update", args=[rate.pk]))

        self.assertContains(response, 'type="date"')
        self.assertContains(response, 'value="2025-11-01"')

    def test_update_and_delete(self):
        rate = self.create_rate()

        response = self.client.post(
            reverse("currencies:rate-update", args=[rate.pk]),
            {
                "from_currency": self.dollar.pk,
                "to_currency": self.euro.pk,
                "rate": "0.95",
                "date": "2025-11-01",
            },
        )

        self.assertRedirects(response, reverse("currencies:rates"))
        rate.refresh_from_db()
        self.assertEqual(rate.rate, Decimal("0.95"))

        response = self.client.post(reverse("currencies:rate-delete", args=[rate.pk]))

        self.assertRedirects(response, reverse("currencies:rates"))
        self.assertFalse(ExchangeRate.objects.exists())

    def test_cannot_change_other_users_rates(self):
        other_user = self.create_user(email="richard.roe@example.com")
        rate = self.create_rate(
            author=other_user,
            from_currency=self.create_currency(author=other_user),
            to_currency=self.create_currency(name="Euro", author=other_user),
        )

        for name in ("currencies:rate-update", "currencies:rate-delete"):
            with self.subTest(name):
                response = self.client.get(reverse(name, args=[rate.pk]))
                self.assertEqual(response.status_code, 404)
