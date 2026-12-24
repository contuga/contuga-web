import datetime
import socket
import time
from unittest import mock

import httpx2
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from google.genai import errors as genai_errors
from google.genai import types

from contuga.contrib.ai import constants
from contuga.contrib.ai.exceptions import (
    AIError,
    ExtractionFailed,
    InvalidCredentials,
    NotConfigured,
    RateLimited,
)
from contuga.contrib.ai.rate_limit import hit_rate_limit
from contuga.mixins import TestMixin

from ..extractors.claude import ClaudeExtractor
from ..extractors.fake import FakeExtractor
from ..extractors.gemini import GeminiExtractor
from ..extractors.openai_compatible import OpenAICompatibleExtractor
from ..models import AIProviderCredential
from ..views import MAX_API_KEY_LENGTH
from .utils import API_KEY, FakeTransport, json_response

BASE_URL = "https://llm.example.com/v1"
PUBLIC_ADDRINFO = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
DEFAULTS = {"claude": "claude-haiku-5-5", "gemini": "gemini-3.5-flash-lite"}


def claude_page(ids, has_more=False):
    return json_response(
        200,
        {
            "data": [
                {
                    "id": model_id,
                    "type": "model",
                    "display_name": model_id,
                    "created_at": "2026-01-01T00:00:00Z",
                }
                for model_id in ids
            ],
            "has_more": has_more,
            "first_id": ids[0] if ids else None,
            "last_id": ids[-1] if ids else None,
        },
    )


def openai_models(ids):
    return json_response(
        200,
        {
            "object": "list",
            "data": [
                {"id": i, "object": "model", "created": 0, "owned_by": "x"} for i in ids
            ],
        },
    )


def api_error(code, status):
    body = {"error": {"code": code, "status": status, "message": "boom"}}
    cls = genai_errors.ClientError if code < 500 else genai_errors.ServerError
    return cls(code, body)


@override_settings(RECEIPT_DEFAULT_MODELS=DEFAULTS)
class ClaudeListModelsTests(SimpleTestCase):
    def extractor(self, *replies):
        self.transport = FakeTransport(*replies)
        extractor = ClaudeExtractor(api_key=API_KEY, transport=self.transport)
        extractor.max_retries = 0
        return extractor

    def test_lists_sorted_default_first_and_deduped(self):
        extractor = self.extractor(
            claude_page(["claude-sonnet-5", "claude-haiku-5-5", "claude-a", "claude-a"])
        )
        self.assertEqual(
            extractor.list_models(),
            ["claude-haiku-5-5", "claude-a", "claude-sonnet-5"],
        )
        request = self.transport.requests[0]
        self.assertEqual(request.method, "GET")
        self.assertEqual(request.url.path, "/v1/models")

    def test_follows_pagination(self):
        extractor = self.extractor(
            claude_page(["claude-b"], has_more=True), claude_page(["claude-a"])
        )
        self.assertEqual(extractor.list_models(), ["claude-a", "claude-b"])
        self.assertEqual(len(self.transport.requests), 2)
        self.assertEqual(self.transport.requests[1].url.params["after_id"], "claude-b")

    def test_default_not_listed_is_not_added(self):
        extractor = self.extractor(claude_page(["claude-b", "claude-a"]))
        self.assertEqual(extractor.list_models(), ["claude-a", "claude-b"])

    def test_error_mapping(self):
        cases = [
            (json_response(401, {"error": {"message": API_KEY}}), InvalidCredentials),
            (json_response(429, {"error": {"message": "slow"}}), RateLimited),
            (json_response(500, {"error": {"message": "x"}}), ExtractionFailed),
            (httpx2.ConnectError("down"), ExtractionFailed),
        ]
        for reply, expected in cases:
            with self.subTest(expected=expected):
                with self.assertRaises(expected) as context:
                    self.extractor(reply).list_models()
                self.assertNotIn(API_KEY, str(context.exception))
                self.assertIsNone(context.exception.__cause__)

    def test_missing_key(self):
        with self.assertRaises(NotConfigured):
            ClaudeExtractor(api_key="").list_models()


@override_settings(RECEIPT_DEFAULT_MODELS=DEFAULTS)
class GeminiListModelsTests(SimpleTestCase):
    def setUp(self):
        patcher = mock.patch("contuga.contrib.ai.providers.gemini.genai.Client")
        self.client_class = patcher.start()
        self.addCleanup(patcher.stop)
        self.list = self.client_class.return_value.models.list

    @staticmethod
    def model(name, actions):
        return types.Model(name=name, supported_actions=actions)

    def test_filters_to_generate_content_and_strips_prefix(self):
        self.list.return_value = iter(
            [
                self.model("models/gemini-z", ["generateContent", "countTokens"]),
                self.model("models/gemini-3.5-flash-lite", ["generateContent"]),
                self.model("models/text-embedding-004", ["embedContent"]),
                self.model("models/no-actions", None),
                self.model("models/gemini-a", ["generateContent"]),
            ]
        )
        self.assertEqual(
            GeminiExtractor(api_key=API_KEY).list_models(),
            ["gemini-3.5-flash-lite", "gemini-a", "gemini-z"],
        )
        self.client_class.return_value.close.assert_called_once()

    def test_error_mapping(self):
        cases = [
            (api_error(403, "PERMISSION_DENIED"), InvalidCredentials),
            (api_error(429, "RESOURCE_EXHAUSTED"), RateLimited),
            (api_error(500, "INTERNAL"), ExtractionFailed),
            (httpx2.ConnectError("down"), ExtractionFailed),
        ]
        for error, expected in cases:
            with self.subTest(expected=expected):
                self.list.side_effect = error
                with self.assertRaises(expected) as context:
                    GeminiExtractor(api_key=API_KEY).list_models()
                self.assertIsNone(context.exception.__cause__)

    def test_missing_key(self):
        with self.assertRaises(NotConfigured):
            GeminiExtractor(api_key="").list_models()
        self.client_class.assert_not_called()


@override_settings(RECEIPT_ALLOW_PRIVATE_ENDPOINTS=False, RECEIPT_DEFAULT_MODELS={})
@mock.patch("socket.getaddrinfo", return_value=PUBLIC_ADDRINFO)
class OpenAICompatibleListModelsTests(SimpleTestCase):
    def extractor(self, *replies, base_url=BASE_URL):
        self.transport = FakeTransport(*replies)
        extractor = OpenAICompatibleExtractor(
            api_key=API_KEY, base_url=base_url, transport=self.transport
        )
        extractor.max_retries = 0
        return extractor

    def test_lists_sorted_and_deduped(self, _getaddrinfo):
        extractor = self.extractor(openai_models(["b", "a", "b"]))
        self.assertEqual(extractor.list_models(), ["a", "b"])
        request = self.transport.requests[0]
        self.assertEqual(request.method, "GET")
        self.assertEqual(str(request.url), f"{BASE_URL}/models")

    def test_private_base_url_makes_no_request(self, _getaddrinfo):
        extractor = self.extractor(base_url="http://10.0.0.5/v1")
        with self.assertRaises(InvalidCredentials):
            extractor.list_models()
        self.assertEqual(self.transport.requests, [])

    def test_does_not_follow_redirects(self, _getaddrinfo):
        redirect = httpx2.Response(302, headers={"location": "http://10.0.0.5/x"})
        extractor = self.extractor(redirect)
        with self.assertRaises(ExtractionFailed):
            extractor.list_models()
        self.assertEqual(len(self.transport.requests), 1)

    def test_error_mapping(self, _getaddrinfo):
        cases = [
            (json_response(401, {"error": {"message": "no"}}), InvalidCredentials),
            (json_response(429, {"error": {"message": "slow"}}), RateLimited),
            (json_response(500, {"error": {"message": "x"}}), ExtractionFailed),
            (httpx2.ConnectError("down"), ExtractionFailed),
        ]
        for reply, expected in cases:
            with self.subTest(expected=expected):
                with self.assertRaises(expected) as context:
                    self.extractor(reply).list_models()
                self.assertNotIn(API_KEY, str(context.exception))


@override_settings(RECEIPT_DEFAULT_MODELS=DEFAULTS)
class FakeListModelsTests(SimpleTestCase):
    def test_fixed_list(self):
        self.assertEqual(
            FakeExtractor().list_models(), ["fake-model-a", "fake-model-b"]
        )

    def test_invalid_key(self):
        with self.assertRaises(InvalidCredentials):
            FakeExtractor(api_key="invalid").list_models()


@override_settings(RECEIPT_DEFAULT_MODELS=DEFAULTS)
class ModelListViewTests(TestCase, TestMixin):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = self.create_user()
        self.client.force_login(self.user)
        self.url = reverse("receipts:models", args=[constants.CLAUDE])

        patcher = mock.patch(
            "contuga.contrib.receipts.views.get_extractor_for_credential"
        )
        self.get_extractor = patcher.start()
        self.addCleanup(patcher.stop)
        self.extractor = self.get_extractor.return_value
        self.extractor.list_models.return_value = ["claude-haiku-5-5", "claude-x"]

    def make_credential(self, user=None, provider=constants.CLAUDE, key="sk-saved-1"):
        credential = AIProviderCredential(user=user or self.user, provider=provider)
        credential.set_api_key(key)
        credential.save()
        return credential

    def used_key(self):
        return self.get_extractor.call_args.args[0].api_key

    def test_returns_models_and_default(self):
        response = self.client.post(self.url, {"api_key": "sk-typed-1", "model": ""})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"models": ["claude-haiku-5-5", "claude-x"], "default": "claude-haiku-5-5"},
        )
        self.assertEqual(self.used_key(), "sk-typed-1")
        self.assertNotContains(response, "sk-typed-1")
        self.assertEqual(AIProviderCredential.objects.count(), 0)

    def test_blank_key_uses_own_saved_credential(self):
        self.make_credential()
        response = self.client.post(self.url, {"api_key": ""})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.used_key(), "sk-saved-1")
        self.assertNotContains(response, "sk-saved-1")

    def test_blank_key_never_uses_another_users_credential(self):
        self.make_credential(
            user=self.create_user(email="other@example.com"), key="sk-other-1"
        )
        self.client.post(self.url, {"api_key": ""})
        self.assertEqual(self.used_key(), "")

    def test_saved_key_not_sent_to_a_different_base_url(self):
        saved = AIProviderCredential(
            user=self.user,
            provider=constants.OPENAI_COMPATIBLE,
            base_url="https://saved.example.com/v1",
            model="m",
        )
        saved.set_api_key("sk-saved-1")
        saved.save()
        url = reverse("receipts:models", args=[constants.OPENAI_COMPATIBLE])

        with mock.patch("contuga.contrib.receipts.views.validate_base_url"):
            self.client.post(
                url, {"api_key": "", "base_url": "https://other.example/v1"}
            )
            self.assertEqual(self.used_key(), "")

            self.client.post(
                url, {"api_key": "", "base_url": "https://saved.example.com/v1"}
            )
            self.assertEqual(self.used_key(), "sk-saved-1")

    def test_typed_key_wins_over_saved(self):
        self.make_credential()
        self.client.post(self.url, {"api_key": "sk-typed-1"})
        self.assertEqual(self.used_key(), "sk-typed-1")

    def test_private_base_url_rejected_without_a_call(self):
        url = reverse("receipts:models", args=[constants.OPENAI_COMPATIBLE])
        response = self.client.post(url, {"base_url": "http://10.0.0.5/v1"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())
        self.get_extractor.assert_not_called()

    def test_openai_compatible_requires_base_url(self):
        url = reverse("receipts:models", args=[constants.OPENAI_COMPATIBLE])
        response = self.client.post(url, {"api_key": "k"})
        self.assertEqual(response.status_code, 400)
        self.get_extractor.assert_not_called()

    def test_openai_compatible_has_no_default(self):
        url = reverse("receipts:models", args=[constants.OPENAI_COMPATIBLE])
        with mock.patch("socket.getaddrinfo", return_value=PUBLIC_ADDRINFO):
            response = self.client.post(url, {"base_url": BASE_URL})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["default"], "")
        self.assertEqual(self.get_extractor.call_args.args[0].base_url, BASE_URL)

    def test_error_statuses(self):
        cases = [
            (NotConfigured("n"), 400),
            (InvalidCredentials("i"), 401),
            (RateLimited("r"), 429),
            (ExtractionFailed("e"), 502),
        ]
        for error, status in cases:
            with self.subTest(status=status):
                cache.clear()
                self.extractor.list_models.side_effect = error
                response = self.client.post(self.url, {"api_key": "k"})
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json(), {"error": str(error)})

    def test_unclassified_receipt_error_is_a_generic_502(self):
        self.extractor.list_models.side_effect = AIError("internal detail")
        response = self.client.post(self.url, {"api_key": "k"})
        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json(), {"error": "The model list could not be loaded."}
        )

    def test_oversized_input_is_rejected_without_a_call(self):
        for data in (
            {"api_key": "k" * (MAX_API_KEY_LENGTH + 1)},
            {"api_key": "k", "model": "m" * 129},
        ):
            with self.subTest(fields=list(data)):
                response = self.client.post(self.url, data)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {"error": "The request is invalid."})
        self.get_extractor.assert_not_called()

    def test_errors_are_not_cached(self):
        self.extractor.list_models.side_effect = ExtractionFailed("e")
        self.client.post(self.url, {"api_key": "k"})
        self.extractor.list_models.side_effect = None
        response = self.client.post(self.url, {"api_key": "k"})
        self.assertEqual(response.status_code, 200)

    def test_cached_for_same_inputs(self):
        self.client.post(self.url, {"api_key": "k1"})
        self.client.post(self.url, {"api_key": "k1"})
        self.assertEqual(self.extractor.list_models.call_count, 1)

        self.client.post(self.url, {"api_key": "k2"})
        self.assertEqual(self.extractor.list_models.call_count, 2)

    def test_cache_does_not_store_the_raw_key(self):
        with mock.patch("contuga.contrib.receipts.views.cache") as fake_cache:
            fake_cache.get.return_value = None
            fake_cache.add.return_value = True
            fake_cache.incr.return_value = 1
            self.client.post(self.url, {"api_key": "sk-typed-1"})
        keys = [call.args[0] for call in fake_cache.get.call_args_list]
        keys += [call.args[0] for call in fake_cache.set.call_args_list]
        self.assertTrue(keys)
        self.assertFalse([key for key in keys if "sk-typed-1" in str(key)])

    def test_cache_is_per_user(self):
        self.client.post(self.url, {"api_key": "k1"})
        self.client.force_login(self.create_user(email="other@example.com"))
        self.client.post(self.url, {"api_key": "k1"})
        self.assertEqual(self.extractor.list_models.call_count, 2)

    @override_settings(RECEIPT_MODEL_LIST_RATE_LIMIT=(2, 3600))
    def test_rate_limited(self):
        for _attempt in range(2):
            response = self.client.post(self.url, {"api_key": "k"})
            self.assertEqual(response.status_code, 200)
        response = self.client.post(self.url, {"api_key": "k"})
        self.assertEqual(response.status_code, 429)
        self.assertIn("error", response.json())

        self.client.force_login(self.create_user(email="other@example.com"))
        self.assertEqual(self.client.post(self.url, {"api_key": "k"}).status_code, 200)

    def test_requires_login(self):
        self.client.logout()
        response = self.client.post(self.url, {"api_key": "k"})
        self.assertEqual(response.status_code, 302)
        self.get_extractor.assert_not_called()

    def test_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.post(self.url, {"api_key": "k"})
        self.assertEqual(response.status_code, 403)
        self.get_extractor.assert_not_called()

    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_unknown_provider_is_404(self):
        url = reverse("receipts:models", args=["nope"])
        self.assertEqual(self.client.post(url, {}).status_code, 404)

    def test_key_not_logged(self):
        self.extractor.list_models.side_effect = ExtractionFailed("failed")
        with self.assertNoLogs("contuga", level="DEBUG"):
            self.client.post(self.url, {"api_key": "sk-typed-1"})


class CredentialFormTemplateTests(TestCase, TestMixin):
    def setUp(self):
        self.client.force_login(self.create_user())

    def test_form_has_datalist_and_load_button(self):
        for provider in constants.PROVIDERS:
            with self.subTest(provider=provider):
                url = reverse("receipts:credential-form", args=[provider])
                response = self.client.get(url)
                self.assertContains(response, 'list="model-options"')
                self.assertContains(response, '<datalist id="model-options">')
                self.assertContains(response, "Load models")
                self.assertContains(
                    response, reverse("receipts:models", args=[provider])
                )


class HitRateLimitTests(TestCase, TestMixin):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = self.create_user()

    def test_counts_per_user_and_scope(self):
        other = self.create_user(email="other@example.com")
        limit = (2, 60)
        self.assertTrue(hit_rate_limit("a", self.user, limit))
        self.assertTrue(hit_rate_limit("a", self.user, limit))
        self.assertFalse(hit_rate_limit("a", self.user, limit))
        self.assertTrue(hit_rate_limit("b", self.user, limit))
        self.assertTrue(hit_rate_limit("a", other, limit))

    def test_the_database_cache_of_production(self):
        limit = (2, 3600)
        with override_settings(
            CACHES={
                "default": {
                    "BACKEND": "django.core.cache.backends.db.DatabaseCache",
                    "LOCATION": "test_cache",
                }
            }
        ):
            call_command("createcachetable")
            self.assertTrue(hit_rate_limit("a", self.user, limit))
            self.assertTrue(hit_rate_limit("a", self.user, limit))
            # Past the 5 minutes that incr() would have reset the expiry to.
            later = time.time() + 1800
            with (
                mock.patch(
                    "django.core.cache.backends.db.tz_now",
                    return_value=timezone.now() + datetime.timedelta(seconds=1800),
                ),
                mock.patch("time.time", return_value=later),
            ):
                self.assertFalse(hit_rate_limit("a", self.user, limit))
