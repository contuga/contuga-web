from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

UserModel = get_user_model()


class ContugaTestCase(APITestCase):
    def test_token_is_required(self):
        url = reverse("user-list")

        UserModel.objects.create_user("john.doe@example.com", "password")

        response = self.client.get(url, format="json")

        # Assert status code is correct
        self.assertEqual(response.status_code, 403)

        # Assert correct data is returned
        expected_response = {
            "detail": _("Authentication credentials were not provided.")
        }

        self.assertDictEqual(response.json(), expected_response)

    def get_token(self, password):
        return self.client.post(
            "/en/api/token/",
            {"username": "john.doe@example.com", "password": password},
        )

    def test_get_a_token(self):
        user = UserModel.objects.create_user("john.doe@example.com", "password")

        response = self.get_token("password")

        self.assertEqual(response.status_code, 200)
        client = APIClient(HTTP_AUTHORIZATION="Token " + response.json()["token"])
        [found] = client.get(reverse("user-list")).json()["results"]
        self.assertEqual(found["email"], user.email)

    def test_no_token_with_a_wrong_password(self):
        UserModel.objects.create_user("john.doe@example.com", "password")

        self.assertEqual(self.get_token("wrong").status_code, 400)
        self.assertFalse(Token.objects.exists())

    def test_a_token_stops_working_when_the_user_is_deactivated(self):
        user = UserModel.objects.create_user("john.doe@example.com", "password")
        token = Token.objects.create(user=user)
        user.is_active = False
        user.save()

        client = APIClient(HTTP_AUTHORIZATION="Token " + token.key)

        self.assertEqual(client.get(reverse("user-list")).status_code, 403)
        self.assertEqual(self.get_token("password").status_code, 400)

    def test_root_lists_the_endpoints(self):
        user = UserModel.objects.create_user("john.doe@example.com", "password")
        self.client.force_authenticate(user)

        response = self.client.get(reverse("api-root"))

        self.assertIn(reverse("transaction-list"), response.json()["transactions"])

    def test_docs(self):
        response = self.client.get(reverse("swagger-ui"))

        self.assertContains(response, reverse("schema"))
