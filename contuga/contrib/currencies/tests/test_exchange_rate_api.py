from decimal import Decimal

from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from contuga.mixins import TestMixin

from ..models import ExchangeRate


class ExchangeRateAPITestCase(APITestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.dollar = self.create_currency(name="US Dollar", code="USD")

        token, _ = Token.objects.get_or_create(user=self.user)
        self.client = APIClient(HTTP_AUTHORIZATION="Token " + token.key)

    def currency_url(self, currency):
        return "http://testserver" + reverse("currency-detail", args=[currency.pk])

    def payload(self, from_currency=None, to_currency=None, rate="0.920000"):
        return {
            "from_currency": self.currency_url(from_currency or self.dollar),
            "to_currency": self.currency_url(to_currency or self.euro),
            "rate": rate,
            "date": "2025-11-01",
        }

    def test_requires_authentication(self):
        response = APIClient().get(reverse("exchange-rate-list"))

        self.assertEqual(response.status_code, 403)

    def test_create_list_update_and_delete(self):
        response = self.client.post(reverse("exchange-rate-list"), self.payload())

        self.assertEqual(response.status_code, 201, response.json())
        rate = ExchangeRate.objects.get()
        self.assertEqual(rate.author, self.user)
        self.assertEqual(rate.rate, Decimal("0.92"))

        response = self.client.get(reverse("exchange-rate-list"))

        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(response.json()["results"][0]["rate"], "0.9200000000")

        url = reverse("exchange-rate-detail", args=[rate.pk])
        response = self.client.patch(url, {"rate": "0.930000"})

        self.assertEqual(response.status_code, 200, response.json())
        rate.refresh_from_db()
        self.assertEqual(rate.rate, Decimal("0.93"))

        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertFalse(ExchangeRate.objects.exists())

    def test_rejects_invalid_rates(self):
        other_user = self.create_user(email="richard.roe@example.com")
        cases = {
            "from_currency": self.payload(
                from_currency=self.create_currency(author=other_user)
            ),
            "to_currency": self.payload(to_currency=self.dollar),
            "rate": self.payload(rate="0"),
        }

        for field, payload in cases.items():
            with self.subTest(field):
                response = self.client.post(reverse("exchange-rate-list"), payload)

                self.assertEqual(response.status_code, 400)
                self.assertEqual(list(response.json()), [field])

    def test_one_rate_per_pair_and_day(self):
        self.client.post(reverse("exchange-rate-list"), self.payload())

        response = self.client.post(reverse("exchange-rate-list"), self.payload())

        self.assertEqual(response.status_code, 400)
        self.assertIn("non_field_errors", response.json())

    def test_patching_into_the_same_currency_is_rejected(self):
        rate = ExchangeRate.objects.create(
            author=self.user,
            from_currency=self.dollar,
            to_currency=self.euro,
            rate=Decimal("0.92"),
        )

        response = self.client.patch(
            reverse("exchange-rate-detail", args=[rate.pk]),
            {"to_currency": self.currency_url(self.dollar)},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(list(response.json()), ["to_currency"])

    def test_other_users_rates_are_hidden(self):
        other_user = self.create_user(email="richard.roe@example.com")
        rate = ExchangeRate.objects.create(
            author=other_user,
            from_currency=self.create_currency(author=other_user),
            to_currency=self.create_currency(name="Euro", author=other_user),
            rate=Decimal("2"),
        )

        self.assertEqual(
            self.client.get(reverse("exchange-rate-list")).json()["count"], 0
        )
        response = self.client.get(reverse("exchange-rate-detail", args=[rate.pk]))
        self.assertEqual(response.status_code, 404)
