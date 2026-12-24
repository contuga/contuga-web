from types import SimpleNamespace
from unittest import mock

from cryptography.fernet import Fernet
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from contuga.contrib.ai import constants
from contuga.contrib.ai.exceptions import (
    ExtractionFailed,
    InvalidCredentials,
    NotConfigured,
    RateLimited,
)
from contuga.mixins import TestMixin

from .. import services
from ..extractors import get_extractor, get_extractor_for_credential
from ..extractors.claude import ClaudeExtractor
from ..extractors.fake import FakeExtractor
from ..extractors.gemini import GeminiExtractor
from ..extractors.openai_compatible import OpenAICompatibleExtractor
from ..models import AIProviderCredential
from ..verification import get_verifier, verify_credential
from .utils import CONTEXT

EXTRACTOR_CLASSES = {
    constants.CLAUDE: ClaudeExtractor,
    constants.GEMINI: GeminiExtractor,
    constants.OPENAI_COMPATIBLE: OpenAICompatibleExtractor,
}


class CredentialMixin(TestMixin):
    def make_credential(self, provider=constants.CLAUDE, key="sk-abcdef1234", **kwargs):
        credential = AIProviderCredential(user=self.user, provider=provider, **kwargs)
        credential.set_api_key(key)
        credential.save()
        return credential

    def select_provider(self, provider):
        self.user.settings.receipt_provider = provider
        self.user.settings.save()


@override_settings(RECEIPT_EXTRACTOR_OVERRIDE=None)
class GetExtractorTests(TestCase, CredentialMixin):
    def setUp(self):
        self.user = self.create_user()

    def test_not_enabled(self):
        self.make_credential()
        with self.assertRaises(NotConfigured):
            get_extractor(self.user)

    def test_missing_credential(self):
        self.select_provider(constants.GEMINI)
        self.make_credential(provider=constants.CLAUDE)
        with self.assertRaises(NotConfigured):
            get_extractor(self.user)

    def test_unknown_kinds_of_receipts_are_refused(self):
        for provider in EXTRACTOR_CLASSES:
            with self.subTest(provider=provider):
                extractor = get_extractor_for_credential(
                    self.make_credential(
                        provider=provider, base_url="https://llm.example.com/v1"
                    )
                )
                with self.assertRaisesMessage(ExtractionFailed, "this kind of file"):
                    extractor.extract(SimpleNamespace(kind="html"), CONTEXT)

    def test_missing_settings(self):
        self.user.settings.delete()
        with self.assertRaises(NotConfigured):
            get_extractor(self.user)

    def test_other_users_credential_is_not_used(self):
        other = self.create_user(email="other@example.com")
        credential = AIProviderCredential(user=other, provider=constants.CLAUDE)
        credential.set_api_key("sk-other")
        credential.save()
        self.select_provider(constants.CLAUDE)
        with self.assertRaises(NotConfigured):
            get_extractor(self.user)

    def test_provider_selection(self):
        for provider, extractor_class in EXTRACTOR_CLASSES.items():
            with self.subTest(provider=provider):
                self.make_credential(
                    provider=provider,
                    key=f"key-{provider}",
                    model="my-model",
                    base_url=(
                        "https://llm.example.com/v1"
                        if provider == constants.OPENAI_COMPATIBLE
                        else ""
                    ),
                )
                self.select_provider(provider)
                extractor = get_extractor(self.user)
                self.assertIsInstance(extractor, extractor_class)
                self.assertEqual(extractor.api_key, f"key-{provider}")
                self.assertEqual(extractor.model, "my-model")

    @override_settings(
        RECEIPT_DEFAULT_MODELS={"claude": "claude-haiku-5-5", "gemini": "gemini-x"}
    )
    def test_default_models(self):
        self.make_credential(provider=constants.CLAUDE)
        self.make_credential(provider=constants.GEMINI)
        self.select_provider(constants.CLAUDE)
        self.assertEqual(get_extractor(self.user).model, "claude-haiku-5-5")
        self.select_provider(constants.GEMINI)
        self.assertEqual(get_extractor(self.user).model, "gemini-x")

    def test_unreadable_key(self):
        credential = self.make_credential()
        self.select_provider(constants.CLAUDE)
        with override_settings(FIELD_ENCRYPTION_KEYS=[Fernet.generate_key().decode()]):
            with self.assertRaises(InvalidCredentials):
                get_extractor(self.user)
            with self.assertRaises(InvalidCredentials):
                get_extractor_for_credential(credential)

    def test_unknown_provider(self):
        credential = AIProviderCredential(user=self.user, provider="nope")
        with self.assertRaises(NotConfigured):
            get_extractor_for_credential(credential)

    def test_missing_encryption_keys_mean_scanning_is_not_set_up(self):
        credential = self.make_credential()
        self.select_provider(constants.CLAUDE)
        with override_settings(FIELD_ENCRYPTION_KEYS=[]):
            with self.assertRaises(NotConfigured):
                get_extractor(self.user)
            with self.assertRaises(NotConfigured):
                get_extractor_for_credential(credential)

    @override_settings(RECEIPT_EXTRACTOR_OVERRIDE="fake")
    def test_fake_override(self):
        # Even without any configuration.
        self.assertIsInstance(get_extractor(self.user), FakeExtractor)
        self.make_credential()
        self.select_provider(constants.CLAUDE)
        self.assertIsInstance(get_extractor(self.user), FakeExtractor)


@override_settings(RECEIPT_EXTRACTOR_OVERRIDE=None)
class VerificationWiringTests(TestCase, CredentialMixin):
    def setUp(self):
        self.user = self.create_user()

    def test_unknown_provider(self):
        self.assertIsNone(get_verifier("nope"))

    def test_credential_of_an_unknown_provider_cannot_be_verified(self):
        credential = AIProviderCredential(user=self.user, provider="nope")
        with self.assertRaises(NotConfigured):
            verify_credential(credential)

    def test_prepare_credential_rejects_an_unknown_provider(self):
        with self.assertRaises(ValidationError) as ctx:
            services.prepare_credential(self.user, "nope", "k", "", "")
        self.assertIn("provider", ctx.exception.message_dict)

    def test_real_verifier_is_used_for_each_provider(self):
        for provider, extractor_class in EXTRACTOR_CLASSES.items():
            with self.subTest(provider=provider):
                credential = AIProviderCredential(
                    user=self.user, provider=provider, model="m"
                )
                credential.set_api_key("sk-test")
                with mock.patch.object(extractor_class, "verify_key") as verify_key:
                    verify_credential(credential)
                verify_key.assert_called_once_with()

    def test_rejected_key_is_not_saved(self):
        with mock.patch.object(
            ClaudeExtractor,
            "verify_key",
            side_effect=InvalidCredentials("The API key was rejected by the provider."),
        ):
            with self.assertRaisesMessage(ValidationError, "The API key was rejected"):
                services.save_credential(self.user, constants.CLAUDE, "sk-bad", "", "")
        self.assertFalse(AIProviderCredential.objects.exists())

    def test_other_receipt_errors_are_form_errors(self):
        with mock.patch.object(
            GeminiExtractor, "verify_key", side_effect=RateLimited("Slow down.")
        ):
            with self.assertRaisesMessage(ValidationError, "Slow down."):
                services.save_credential(self.user, constants.GEMINI, "k", "", "")
        self.assertFalse(AIProviderCredential.objects.exists())

    def test_verified_key_is_saved(self):
        with mock.patch.object(ClaudeExtractor, "verify_key") as verify_key:
            credential = services.save_credential(
                self.user, constants.CLAUDE, "sk-good", "", ""
            )
        verify_key.assert_called_once_with()
        self.assertIsNotNone(credential.last_verified_at)

    @override_settings(RECEIPT_EXTRACTOR_OVERRIDE="fake")
    def test_fake_override_rejects_the_invalid_key(self):
        credential = AIProviderCredential(user=self.user, provider=constants.CLAUDE)
        credential.set_api_key("invalid")
        with self.assertRaises(InvalidCredentials):
            verify_credential(credential)
        credential.set_api_key("anything-else")
        verify_credential(credential)
