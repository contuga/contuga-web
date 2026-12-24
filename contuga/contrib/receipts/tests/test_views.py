import socket
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from contuga.contrib.ai import constants
from contuga.mixins import TestMixin

from ..models import AIProviderCredential

PUBLIC_ADDRINFO = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


class CredentialViewTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.client.force_login(self.user)
        self.url = reverse("receipts:credential-form", args=[constants.CLAUDE])

    def make_credential(
        self, user=None, provider=constants.CLAUDE, key="sk-abcdef1234"
    ):
        credential = AIProviderCredential(user=user or self.user, provider=provider)
        credential.set_api_key(key)
        credential.save()
        return credential

    def test_requires_login(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)

    def test_unknown_provider_is_404(self):
        response = self.client.get(reverse("receipts:credential-form", args=["nope"]))
        self.assertEqual(response.status_code, 404)

    def test_create(self):
        response = self.client.post(
            self.url, {"api_key": "sk-abcdef1234", "model": ""}, follow=True
        )
        self.assertRedirects(response, reverse("settings:detail"))

        credential = self.user.ai_credentials.get()
        self.assertEqual(credential.api_key, "sk-abcdef1234")
        self.assertIsNotNone(credential.last_verified_at)

        # Only the masked key is shown
        self.assertContains(response, "••••1234")
        self.assertNotContains(response, "sk-abcdef1234")

    def test_create_requires_key_for_native_provider(self):
        response = self.client.post(self.url, {"api_key": "", "model": ""})
        self.assertEqual(response.status_code, 200)
        self.assertIn("api_key", response.context["form"].errors)
        self.assertEqual(AIProviderCredential.objects.count(), 0)

    def test_replace_with_blank_keeps_key(self):
        self.make_credential()
        self.client.post(self.url, {"api_key": "", "model": "new-model"})

        credential = self.user.ai_credentials.get()
        self.assertEqual(credential.api_key, "sk-abcdef1234")
        self.assertEqual(credential.model, "new-model")
        self.assertIsNotNone(credential.last_verified_at)

    def test_replace_with_new_key(self):
        self.make_credential()
        self.client.post(self.url, {"api_key": "sk-newkey9999", "model": ""})
        self.assertEqual(self.user.ai_credentials.get().api_key, "sk-newkey9999")

    def test_invalid_key_is_rejected_and_not_saved(self):
        response = self.client.post(self.url, {"api_key": "invalid", "model": ""})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertEqual(AIProviderCredential.objects.count(), 0)
        self.assertNotContains(response, 'value="invalid"')

    def test_invalid_replacement_keeps_old_key(self):
        credential = self.make_credential()
        self.client.post(self.url, {"api_key": "invalid", "model": ""})
        credential.refresh_from_db()
        self.assertEqual(credential.api_key, "sk-abcdef1234")
        self.assertIsNone(credential.last_verified_at)

    def test_form_never_renders_the_key(self):
        self.make_credential()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "sk-abcdef1234")
        self.assertNotContains(
            response, self.user.ai_credentials.get().encrypted_api_key
        )

        # Not even when the form is redisplayed after an error
        response = self.client.post(self.url, {"api_key": "invalid"})
        self.assertNotContains(response, 'value="invalid"')

    def test_other_users_credentials_are_not_visible_or_deletable(self):
        other = self.create_user(email="richard.roe@example.com")
        credential = self.make_credential(user=other)
        delete_url = reverse("receipts:credential-delete", args=[constants.CLAUDE])

        self.assertEqual(self.client.get(delete_url).status_code, 404)
        self.assertEqual(self.client.post(delete_url).status_code, 404)
        self.assertTrue(AIProviderCredential.objects.filter(pk=credential.pk).exists())

        # The form for the same provider shows no data from the other user
        response = self.client.get(self.url)
        self.assertNotContains(response, "••••1234")

    def test_delete(self):
        self.make_credential()
        delete_url = reverse("receipts:credential-delete", args=[constants.CLAUDE])

        self.assertEqual(self.client.get(delete_url).status_code, 200)
        response = self.client.post(delete_url)
        self.assertRedirects(response, reverse("settings:detail"))
        self.assertEqual(AIProviderCredential.objects.count(), 0)

    def test_deleting_active_provider_clears_it(self):
        self.make_credential()
        self.make_credential(provider=constants.GEMINI)
        self.user.settings.receipt_provider = constants.CLAUDE
        self.user.settings.save()

        self.client.post(reverse("receipts:credential-delete", args=[constants.GEMINI]))
        self.user.settings.refresh_from_db()
        self.assertEqual(self.user.settings.receipt_provider, constants.CLAUDE)

        self.client.post(reverse("receipts:credential-delete", args=[constants.CLAUDE]))
        self.user.settings.refresh_from_db()
        self.assertEqual(self.user.settings.receipt_provider, "")

    def test_settings_detail_never_renders_the_key(self):
        credential = self.make_credential()
        response = self.client.get(reverse("settings:detail"))
        self.assertNotContains(response, "sk-abcdef1234")
        self.assertNotContains(response, credential.encrypted_api_key)
        self.assertContains(response, "••••1234")

    def test_settings_detail_has_test_button_for_saved_credentials(self):
        self.make_credential()
        response = self.client.get(reverse("settings:detail"))
        self.assertContains(
            response, reverse("receipts:credential-test", args=[constants.CLAUDE])
        )
        self.assertNotContains(
            response, reverse("receipts:credential-test", args=[constants.GEMINI])
        )

    def test_test_records_verification_and_shows_success(self):
        credential = self.make_credential()
        test_url = reverse("receipts:credential-test", args=[constants.CLAUDE])

        response = self.client.post(test_url, follow=True)

        self.assertRedirects(response, reverse("settings:detail"))
        self.assertContains(response, "The API key works.")
        credential.refresh_from_db()
        self.assertIsNotNone(credential.last_verified_at)

    def test_test_shows_error_for_invalid_key(self):
        credential = self.make_credential(key="invalid")
        test_url = reverse("receipts:credential-test", args=[constants.CLAUDE])

        response = self.client.post(test_url, follow=True)

        self.assertRedirects(response, reverse("settings:detail"))
        self.assertContains(response, "alert-danger")
        self.assertNotContains(response, "The API key works.")
        credential.refresh_from_db()
        self.assertIsNone(credential.last_verified_at)

    def test_test_without_credential_is_404(self):
        self.make_credential(user=self.create_user(email="jane.doe@example.com"))
        test_url = reverse("receipts:credential-test", args=[constants.CLAUDE])

        self.assertEqual(self.client.post(test_url).status_code, 404)
        self.assertEqual(self.client.get(test_url).status_code, 405)


@override_settings(RECEIPT_ALLOW_PRIVATE_ENDPOINTS=False)
class OpenAICompatibleViewTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.client.force_login(self.user)
        self.url = reverse(
            "receipts:credential-form", args=[constants.OPENAI_COMPATIBLE]
        )

    def test_get_shows_presets(self):
        response = self.client.get(self.url)
        self.assertContains(response, "https://openrouter.ai/api/v1")
        self.assertContains(response, "Ollama (local)")

    def test_create_without_key(self):
        with mock.patch("socket.getaddrinfo", return_value=PUBLIC_ADDRINFO):
            response = self.client.post(
                self.url,
                {"base_url": "https://example.com/v1", "model": "llava", "api_key": ""},
            )
        self.assertRedirects(response, reverse("settings:detail"))
        credential = self.user.ai_credentials.get()
        self.assertEqual(credential.base_url, "https://example.com/v1")
        self.assertEqual(credential.model, "llava")

    def test_a_new_base_url_needs_the_key_again(self):
        data = {"base_url": "https://example.com/v1", "model": "llava"}
        with mock.patch("socket.getaddrinfo", return_value=PUBLIC_ADDRINFO):
            self.client.post(self.url, {**data, "api_key": "sk-old"})
            data["base_url"] = "https://other.example.com/v1"
            with mock.patch(
                "contuga.contrib.receipts.services.verify_credential"
            ) as verify:
                response = self.client.post(self.url, {**data, "api_key": ""})
            verify.assert_not_called()
            self.assertIn("api_key", response.context["form"].errors)
            credential = self.user.ai_credentials.get()
            self.assertEqual(credential.base_url, "https://example.com/v1")

            self.client.post(self.url, {**data, "api_key": "sk-new"})
        credential.refresh_from_db()
        self.assertEqual(credential.base_url, "https://other.example.com/v1")
        self.assertEqual(credential.api_key, "sk-new")

    def test_base_url_without_a_scheme_gets_https(self):
        with mock.patch("socket.getaddrinfo", return_value=PUBLIC_ADDRINFO):
            self.client.post(
                self.url,
                {"base_url": "example.com/v1", "model": "llava", "api_key": ""},
            )
        self.assertEqual(
            self.user.ai_credentials.get().base_url, "https://example.com/v1"
        )

    def test_model_and_base_url_are_required(self):
        response = self.client.post(self.url, {})
        self.assertEqual(set(response.context["form"].errors), {"base_url", "model"})

    def test_private_base_url_is_rejected(self):
        loopback = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        with mock.patch("socket.getaddrinfo", return_value=loopback):
            response = self.client.post(
                self.url, {"base_url": "https://example.com/v1", "model": "llava"}
            )
        self.assertIn("base_url", response.context["form"].errors)
        self.assertEqual(AIProviderCredential.objects.count(), 0)


class SettingsReceiptProviderTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.client.force_login(self.user)
        self.url = reverse("settings:update")

    def data(self, **extra):
        return {"transactions_per_page": 10, "language": "en", **extra}

    def test_rejects_provider_without_credential(self):
        response = self.client.post(self.url, self.data(receipt_provider="claude"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("receipt_provider", response.context["form"].errors)
        self.user.settings.refresh_from_db()
        self.assertEqual(self.user.settings.receipt_provider, "")

    def test_rejects_other_users_credential(self):
        other = self.create_user(email="richard.roe@example.com")
        AIProviderCredential.objects.create(user=other, provider="claude")
        response = self.client.post(self.url, self.data(receipt_provider="claude"))
        self.assertIn("receipt_provider", response.context["form"].errors)

    def test_accepts_provider_with_credential(self):
        AIProviderCredential.objects.create(user=self.user, provider="claude")
        response = self.client.post(self.url, self.data(receipt_provider="claude"))
        self.assertRedirects(response, reverse("settings:detail"))
        self.user.settings.refresh_from_db()
        self.assertEqual(self.user.settings.receipt_provider, "claude")

    def test_blank_disables(self):
        response = self.client.post(self.url, self.data(receipt_provider=""))
        self.assertRedirects(response, reverse("settings:detail"))
