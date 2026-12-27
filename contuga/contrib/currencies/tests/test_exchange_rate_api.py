from datetime import date
from decimal import Decimal

from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from contuga.mixins import TestMixin

from ..models import ExchangeRate


class ExchangeRateAPITestCase(APITestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()

        token, _ = Token.objects.get_or_create(user=self.user)
        self.client = APIClient(HTTP_AUTHORIZATION="Token " + token.key)

    def test_requires_authentication(self):
        response = APIClient().get(reverse("exchange-rate-list"))

        self.assertEqual(response.status_code, 403)

    def test_rates_can_only_be_read(self):
        rate = ExchangeRate.objects.create(
            code="USD", rate=Decimal("0.92"), date=date(2026, 6, 1)
        )
        list_url = reverse("exchange-rate-list")
        url = reverse("exchange-rate-detail", args=[rate.pk])

        response = self.client.get(list_url)
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(
            response.json()["results"][0],
            {
                "url": f"http://testserver{url}",
                "code": "USD",
                "date": "2026-06-01",
                "rate": "0.92000000000000",
            },
        )
        self.assertEqual(self.client.get(url).status_code, 200)

        for method, target in (
            ("post", list_url),
            ("put", url),
            ("patch", url),
            ("delete", url),
        ):
            with self.subTest(method):
                response = getattr(self.client, method)(target, {"rate": "2"})
                self.assertEqual(response.status_code, 405)
        rate.refresh_from_db()
        self.assertEqual(rate.rate, Decimal("0.92"))
