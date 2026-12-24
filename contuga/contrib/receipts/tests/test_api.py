import json

from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from contuga.contrib.ai import constants
from contuga.mixins import TestMixin

from ..models import AIProviderCredential


class AIProviderCredentialAPITests(APITestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        token, _created = Token.objects.get_or_create(user=self.user)
        self.client = APIClient(HTTP_AUTHORIZATION="Token " + token.key)
        self.list_url = reverse("ai-credential-list")

    def make_credential(
        self, user=None, provider=constants.CLAUDE, key="sk-abcdef1234"
    ):
        credential = AIProviderCredential(user=user or self.user, provider=provider)
        credential.set_api_key(key)
        credential.save()
        return credential

    def assert_no_key(self, response, *secrets):
        body = json.dumps(response.json())
        for secret in ("sk-abcdef1234", "sk-newkey9999", "encrypted", *secrets):
            self.assertNotIn(secret, body)

    def test_requires_authentication(self):
        response = APIClient().get(self.list_url)
        self.assertIn(response.status_code, (401, 403))

    def test_create(self):
        response = self.client.post(
            self.list_url,
            {"provider": "claude", "api_key": "sk-abcdef1234"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assert_no_key(response)
        body = response.json()
        self.assertEqual(body["masked_key"], "••••1234")
        self.assertIsNotNone(body["last_verified_at"])
        self.assertNotIn("api_key", body)
        self.assertEqual(self.user.ai_credentials.get().api_key, "sk-abcdef1234")

    def test_create_invalid_key(self):
        response = self.client.post(
            self.list_url, {"provider": "claude", "api_key": "invalid"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(AIProviderCredential.objects.count(), 0)

    def test_create_without_a_provider(self):
        response = self.client.post(
            self.list_url, {"api_key": "sk-abcdef1234"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("provider", response.json())

    def test_create_duplicate(self):
        self.make_credential()
        response = self.client.post(
            self.list_url, {"provider": "claude", "api_key": "sk-x"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_list_and_detail_never_expose_key(self):
        credential = self.make_credential()
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        self.assert_no_key(response, credential.encrypted_api_key)
        self.assertEqual(response.json()["results"][0]["masked_key"], "••••1234")

        response = self.client.get(
            reverse("ai-credential-detail", args=[credential.pk])
        )
        self.assert_no_key(response, credential.encrypted_api_key)

    def test_patch_without_key_keeps_it(self):
        credential = self.make_credential()
        response = self.client.patch(
            reverse("ai-credential-detail", args=[credential.pk]),
            {"model": "m"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        credential.refresh_from_db()
        self.assertEqual(credential.api_key, "sk-abcdef1234")
        self.assertEqual(credential.model, "m")

    def test_patch_with_new_key(self):
        credential = self.make_credential()
        response = self.client.patch(
            reverse("ai-credential-detail", args=[credential.pk]),
            {"api_key": "sk-newkey9999"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assert_no_key(response)
        credential.refresh_from_db()
        self.assertEqual(credential.api_key, "sk-newkey9999")

    def test_scoped_to_user(self):
        other = self.create_user(email="richard.roe@example.com")
        credential = self.make_credential(user=other)

        self.assertEqual(self.client.get(self.list_url).json()["results"], [])
        detail = reverse("ai-credential-detail", args=[credential.pk])
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.delete(detail).status_code, 404)
        self.assertEqual(self.client.post(detail + "test/").status_code, 404)

    def test_delete_clears_active_provider(self):
        credential = self.make_credential()
        self.user.settings.receipt_provider = "claude"
        self.user.settings.save()

        response = self.client.delete(
            reverse("ai-credential-detail", args=[credential.pk])
        )
        self.assertEqual(response.status_code, 204)
        self.user.settings.refresh_from_db()
        self.assertEqual(self.user.settings.receipt_provider, "")

    def test_delete_keeps_the_active_provider_of_another_credential(self):
        credential = self.make_credential()
        self.make_credential(provider=constants.GEMINI, key="gm-abcdef1234")
        self.user.settings.receipt_provider = constants.GEMINI
        self.user.settings.save()

        response = self.client.delete(
            reverse("ai-credential-detail", args=[credential.pk])
        )
        self.assertEqual(response.status_code, 204)
        self.user.settings.refresh_from_db()
        self.assertEqual(self.user.settings.receipt_provider, constants.GEMINI)

    def test_provider_cannot_be_changed(self):
        credential = self.make_credential()
        response = self.client.patch(
            reverse("ai-credential-detail", args=[credential.pk]),
            {"provider": constants.GEMINI},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("provider", response.json())
        credential.refresh_from_db()
        self.assertEqual(credential.provider, constants.CLAUDE)

    def test_test_action(self):
        credential = self.make_credential()
        url = reverse("ai-credential-test", args=[credential.pk])

        response = self.client.post(url)
        self.assertEqual(response.status_code, 200)
        self.assert_no_key(response)
        credential.refresh_from_db()
        self.assertIsNotNone(credential.last_verified_at)

    def test_test_action_failure(self):
        credential = self.make_credential(key="invalid")
        response = self.client.post(reverse("ai-credential-test", args=[credential.pk]))
        self.assertEqual(response.status_code, 400)
        credential.refresh_from_db()
        self.assertIsNone(credential.last_verified_at)

    def test_settings_endpoint_has_no_key_material(self):
        credential = self.make_credential()
        self.user.settings.receipt_provider = "claude"
        self.user.settings.save()

        response = self.client.get(
            reverse("settings-detail", args=[self.user.settings.pk])
        )
        self.assertEqual(response.json()["receipt_provider"], "claude")
        self.assert_no_key(response, credential.encrypted_api_key)

    def test_settings_patch_rejects_provider_without_credential(self):
        response = self.client.patch(
            reverse("settings-detail", args=[self.user.settings.pk]),
            {"receipt_provider": "gemini"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)


class AIProviderCredentialSerializerTests(APITestCase, TestMixin):
    def test_is_valid_does_not_save(self):
        from rest_framework.test import APIRequestFactory

        from ..serializers import AIProviderCredentialSerializer

        user = self.create_user()
        request = APIRequestFactory().post("/")
        request.user = user
        serializer = AIProviderCredentialSerializer(
            data={"provider": "claude", "api_key": "sk-abcdef1234"},
            context={"request": request},
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertFalse(AIProviderCredential.objects.exists())

        serializer.save()
        self.assertEqual(AIProviderCredential.objects.get().api_key, "sk-abcdef1234")
