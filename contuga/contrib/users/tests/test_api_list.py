import re

from django.core import mail
from django.core.cache import cache
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from contuga.mixins import TestMixin

from ..models import User


class UserListTestCase(APITestCase, TestMixin):
    def setUp(self):
        cache.clear()

    def test_get(self):
        url = reverse("user-list")

        user = self.create_user()

        # Creating another user to make sure the currently logged in user cannot see others
        self.create_user(email="richard.roe@example.com", password="password")

        token, created = Token.objects.get_or_create(user=user)
        self.client = APIClient(HTTP_AUTHORIZATION="Token " + token.key)

        self.client.force_login(user)  # Needed for last_login check

        response = self.client.get(url, format="json")

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert correct data is returned
        expected_response = {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {
                    "url": response.wsgi_request.build_absolute_uri(
                        reverse("user-detail", args=[user.pk])
                    ),
                    "email": user.email,
                    "last_login": user.last_login.astimezone().isoformat(),
                    "date_joined": user.date_joined.astimezone().isoformat(),
                }
            ],
        }

        self.assertDictEqual(response.json(), expected_response)

    def test_post(self):
        url = reverse("user-list")

        data = {"email": "john.doe@example.com", "password": "Secret123+"}

        response = self.client.post(url, data=data, format="json")

        # Assert status code is correct
        self.assertEqual(response.status_code, 201)

        # Assert correct data is returned
        user = User.objects.order_by("pk").last()

        expected_response = {
            "url": response.wsgi_request.build_absolute_uri(
                reverse("user-detail", args=[user.pk])
            ),
            "email": user.email,
            "last_login": None,
            "date_joined": user.date_joined.astimezone().isoformat(),
        }

        self.assertDictEqual(response.json(), expected_response)

    def test_post_needs_the_email_to_be_confirmed(self):
        data = {"email": "john.doe@example.com", "password": "Secret123+"}
        credentials = {"username": data["email"], "password": data["password"]}

        self.client.post(reverse("user-list"), data=data, format="json")

        user = User.objects.get()
        self.assertFalse(user.is_active)
        self.assertEqual(
            self.client.post("/en/api/token/", credentials).status_code, 400
        )

        [message] = mail.outbox
        self.assertEqual(message.to, [user.email])
        link = re.search(r"http://testserver(\S+)", message.body)[1]
        key = link.rstrip("/").rsplit("/", 1)[1]
        self.client.post(link, {"activation_key": key})

        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(
            self.client.post("/en/api/token/", credentials).status_code, 200
        )

    def test_post_cannot_skip_the_confirmation(self):
        data = {
            "email": "john.doe@example.com",
            "password": "Secret123+",
            "is_active": True,
        }

        self.client.post(reverse("user-list"), data=data, format="json")

        self.assertFalse(User.objects.get().is_active)

    def test_post_with_a_weak_password(self):
        for weak in ("12345", "password", "john.doe@example.com"):
            with self.subTest(password=weak):
                response = self.client.post(
                    reverse("user-list"),
                    data={"email": "john.doe@example.com", "password": weak},
                    format="json",
                )

                self.assertEqual(response.status_code, 400)
                self.assertIn("password", response.json())
        self.assertFalse(User.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def register(self, number, forwarded_for):
        return self.client.post(
            reverse("user-list"),
            data={"email": f"user{number}@example.com", "password": "Secret123+"},
            format="json",
            headers={"X-Forwarded-For": forwarded_for},
        ).status_code

    def test_post_is_rate_limited_by_address(self):
        with self.settings(REGISTRATION_RATE_LIMIT=(2, 3600)):
            self.assertEqual(self.register(1, "203.0.113.1"), 201)
            self.assertEqual(self.register(2, "203.0.113.1"), 201)
            self.assertEqual(self.register(3, "203.0.113.1"), 429)
            # Only the last address is added by the proxy.
            self.assertEqual(self.register(3, "198.51.100.7, 203.0.113.1"), 429)
            self.assertEqual(self.register(3, "203.0.113.2"), 201)

        self.assertEqual(User.objects.count(), 3)
        self.assertEqual(len(mail.outbox), 3)

    def test_only_registering_is_rate_limited(self):
        self.client.force_login(self.create_user())

        with self.settings(REGISTRATION_RATE_LIMIT=(0, 3600)):
            response = self.client.get(reverse("user-list"))

        self.assertEqual(response.status_code, 200)

    def test_post_when_registration_is_closed(self):
        with self.settings(REGISTRATION_OPEN=False):
            response = self.client.post(
                reverse("user-list"),
                data={"email": "john.doe@example.com", "password": "Secret123+"},
                format="json",
            )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json(), {"detail": "Registration is currently disallowed"}
        )
        self.assertFalse(User.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_schema_includes_user_endpoints(self):
        response = self.client.get(reverse("schema"), {"format": "json"})

        self.assertEqual(response.status_code, 200)
        self.assertIn(reverse("user-list"), response.json()["paths"])
