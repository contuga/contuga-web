from cryptography.fernet import Fernet
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings

from contuga.contrib.ai import constants
from contuga.mixins import TestMixin

from ..models import AIProviderCredential


class AIProviderCredentialTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()

    def make(self, provider=constants.CLAUDE, key="sk-abcdef1234", **fields):
        credential = AIProviderCredential(user=self.user, provider=provider, **fields)
        credential.set_api_key(key)
        return credential

    def test_key_is_encrypted_and_masked(self):
        credential = self.make()
        credential.save()
        credential.refresh_from_db()

        self.assertNotIn("sk-abcdef1234", credential.encrypted_api_key)
        self.assertEqual(credential.api_key, "sk-abcdef1234")
        self.assertEqual(credential.masked_key, "••••1234")

    def test_str_names_the_provider_and_the_user(self):
        credential = AIProviderCredential(user=self.user, provider=constants.CLAUDE)

        self.assertIn(self.user.email, str(credential))
        self.assertIn("Claude", str(credential))

    def test_blank_key(self):
        credential = self.make(constants.OPENAI_COMPATIBLE, key="")
        self.assertEqual(credential.api_key, "")
        self.assertEqual(credential.masked_key, "")

    def test_native_provider_requires_key(self):
        with self.assertRaises(ValidationError) as ctx:
            self.make(key="").full_clean(validate_constraints=False)
        self.assertIn("api_key", ctx.exception.message_dict)

    def test_native_provider_rejects_base_url(self):
        with self.assertRaises(ValidationError) as ctx:
            self.make(base_url="https://example.com/v1").full_clean(
                validate_constraints=False
            )
        self.assertIn("base_url", ctx.exception.message_dict)

    def test_openai_compatible_requires_base_url_and_model(self):
        with self.assertRaises(ValidationError) as ctx:
            self.make(constants.OPENAI_COMPATIBLE, key="").full_clean(
                validate_constraints=False
            )
        self.assertEqual(set(ctx.exception.message_dict), {"base_url", "model"})

    def test_openai_compatible_key_is_optional(self):
        self.make(
            constants.OPENAI_COMPATIBLE,
            key="",
            base_url="https://example.com/v1",
            model="llava",
        ).full_clean(validate_constraints=False)

    def test_unique_per_user_and_provider(self):
        self.make().save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make().save()

        other = self.create_user(email="richard.roe@example.com")
        AIProviderCredential(user=other, provider=constants.CLAUDE).save()

    def test_deleted_with_user(self):
        self.make().save()
        self.user.delete()
        self.assertEqual(AIProviderCredential.objects.count(), 0)


class MaskedKeyRotationTests(TestCase, TestMixin):
    def test_masked_key_when_key_cannot_be_decrypted(self):
        user = self.create_user()
        credential = AIProviderCredential(user=user, provider=constants.CLAUDE)
        credential.set_api_key("sk-abcdef1234")
        credential.save()

        other_key = Fernet.generate_key().decode()
        with override_settings(FIELD_ENCRYPTION_KEYS=[other_key]):
            masked = AIProviderCredential.objects.get(pk=credential.pk).masked_key

        self.assertNotIn("1234", str(masked))
        self.assertTrue(str(masked))
