import os
from unittest import mock

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from contuga.contrib.ai import constants, exceptions
from contuga.contrib.ai.providers import base as provider_base
from contuga.contrib.settings.models import Settings
from contuga.contrib.transactions.models import Transaction
from contuga.mixins import TestMixin

from ..extractors.fake import FAKE_DESCRIPTION, FakeExtractor
from ..suggestions import get_category_choices
from .helpers import (
    RECEIPT_TEXT,
    PrivateMediaMixin,
    make_encrypted_pdf_bytes,
    make_image_bytes,
    make_pdf_bytes,
    make_pdf_upload,
    make_text_upload,
    make_upload,
)

SECRET_KEY_TEXT = "sk-secret-key-1234"


class ParseTestBase(PrivateMediaMixin, TestCase, TestMixin):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.category = self.create_category()
        self.client.force_login(self.user)
        self.url = reverse("transactions:receipt_parse")

    def post(self, upload=None, **kwargs):
        data = {"receipt": upload if upload is not None else make_upload()}
        return self.client.post(self.url, data, **kwargs)

    def private_files(self):
        return [f for _, _, files in os.walk(self.private_root) for f in files]


class ReceiptParseViewTests(ParseTestBase):
    def test_success(self):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(set(data), {"fields", "warnings"})
        fields = data["fields"]
        self.assertEqual(fields["type"], "expenditure")
        self.assertEqual(fields["amount"], "12.34")
        self.assertEqual(fields["description"], "Fake Market - " + FAKE_DESCRIPTION)
        self.assertEqual(fields["category"], get_category_choices(self.user)[0][0])
        self.assertEqual(fields["account"], str(self.account.pk))

    def test_url(self):
        self.assertTrue(self.url.endswith("/transactions/receipt/parse/"))

    def test_missing_file(self):
        response = self.client.post(self.url, {})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "missing_file")

    def test_invalid_image(self):
        # A JPEG signature followed by garbage.
        upload = SimpleUploadedFile("a.jpg", b"\xff\xd8\xffnot an image", "image/jpeg")
        response = self.post(upload)
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertEqual(body["error"], "invalid_file")
        self.assertTrue(body["message"])

    def test_unsupported_file(self):
        upload = SimpleUploadedFile("a.jpg", b"\x00\x01binary", "image/jpeg")
        response = self.post(upload)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_file")

    @override_settings(RECEIPT_MAX_UPLOAD_MB=0.0001)
    def test_oversize(self):
        response = self.post()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_file")

    @override_settings(RECEIPT_EXTRACTOR_OVERRIDE=None)
    def test_not_configured(self):
        response = self.post()
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertEqual(body["error"], "not_configured")
        self.assertEqual(body["settings_url"], reverse("settings:detail"))

    def test_exception_mapping(self):
        cases = (
            (exceptions.NotConfigured("nc"), 400, "not_configured"),
            (exceptions.InvalidCredentials("ic"), 401, "invalid_credentials"),
            (exceptions.RateLimited("rl"), 429, "rate_limited"),
            (exceptions.ExtractionFailed("ef"), 502, "extraction_failed"),
            (RuntimeError(SECRET_KEY_TEXT), 502, "extraction_failed"),
        )
        for error, status, code in cases:
            with self.subTest(error=type(error).__name__):
                with mock.patch(
                    "contuga.contrib.receipts.parsing.get_extractor",
                    side_effect=error,
                ):
                    response = self.post()
                self.assertEqual(response.status_code, status)
                body = response.json()
                self.assertEqual(body["error"], code)
                self.assertNotIn(SECRET_KEY_TEXT, response.content.decode())

    def test_extractor_error_mapping(self):
        extractor = mock.Mock()
        extractor.extract.side_effect = exceptions.RateLimited("provider limit")
        with mock.patch(
            "contuga.contrib.receipts.parsing.get_extractor", return_value=extractor
        ):
            response = self.post()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["message"], "provider limit")

    def test_error_details(self):
        extractor = mock.Mock(provider=constants.CLAUDE, model="claude-haiku-5-5")
        error = provider_base.rate_limited_error().with_status(429)
        extractor.extract.side_effect = error
        with mock.patch(
            "contuga.contrib.receipts.parsing.get_extractor", return_value=extractor
        ):
            response = self.post()
        self.assertEqual(
            response.json()["details"],
            [
                error.hint,
                "Provider: Claude",
                "Model: claude-haiku-5-5",
                "HTTP status: 429",
            ],
        )

    def test_unexpected_error_details_only_name_the_error(self):
        with mock.patch(
            "contuga.contrib.receipts.parsing.get_extractor",
            side_effect=RuntimeError(SECRET_KEY_TEXT),
        ):
            response = self.post()
        self.assertEqual(response.json()["details"][-1], "Error: RuntimeError")

    def test_unexpected_error_logged_without_details(self):
        with mock.patch(
            "contuga.contrib.receipts.parsing.get_extractor",
            side_effect=RuntimeError(SECRET_KEY_TEXT),
        ):
            with self.assertLogs("contuga.receipts", level="ERROR") as logs:
                self.post()
        self.assertNotIn(SECRET_KEY_TEXT, "".join(logs.output))

    @override_settings(RECEIPT_RATE_LIMIT=(2, 3600))
    def test_rate_limit(self):
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(self.post().status_code, 200)
        response = self.post()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["error"], "rate_limited")
        self.assertEqual(
            response.json()["details"],
            ["Contuga allows 2 scans in 60 minutes, including failed ones."],
        )

    @override_settings(RECEIPT_RATE_LIMIT=(1, 3600))
    def test_rate_limit_counts_failed_requests(self):
        self.assertEqual(self.client.post(self.url, {}).status_code, 400)
        self.assertEqual(self.post().status_code, 429)

    @override_settings(RECEIPT_RATE_LIMIT=(1, 3600))
    def test_rate_limit_is_per_user(self):
        self.assertEqual(self.post().status_code, 200)
        other = self.create_user(email="other@example.com")
        self.client.force_login(other)
        self.assertEqual(self.post().status_code, 200)

    def test_login_required(self):
        self.client.logout()
        response = self.post()
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response.url)

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_csrf_enforced(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.post(self.url, {"receipt": make_upload()})
        self.assertEqual(response.status_code, 403)

    def extract_receipt(self, upload):
        with mock.patch.object(
            FakeExtractor, "extract", autospec=True, side_effect=FakeExtractor.extract
        ) as extract:
            response = self.post(upload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["fields"]["amount"], "12.34")
        return extract.call_args.args[1]

    def test_pdf(self):
        receipt = self.extract_receipt(make_pdf_upload())
        self.assertEqual(receipt.kind, "pdf")
        self.assertEqual(receipt.mime_type, "application/pdf")
        self.assertEqual(receipt.data, make_pdf_bytes())

    def test_pdf_renamed_to_jpg(self):
        upload = make_pdf_upload(name="receipt.jpg", content_type="image/jpeg")
        self.assertEqual(self.extract_receipt(upload).kind, "pdf")

    def test_text(self):
        receipt = self.extract_receipt(make_text_upload(encoding="cp1251"))
        self.assertEqual(receipt.kind, "text")
        self.assertEqual(receipt.text, RECEIPT_TEXT.strip())

    def test_encrypted_pdf(self):
        upload = SimpleUploadedFile(
            "r.pdf", make_encrypted_pdf_bytes(), "application/pdf"
        )
        response = self.post(upload)
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertEqual(body["error"], "invalid_file")
        self.assertIn("password", body["message"])

    def test_pdf_and_text_are_not_saved(self):
        self.assertEqual(self.post(make_pdf_upload()).status_code, 200)
        self.assertEqual(self.post(make_text_upload()).status_code, 200)
        self.assertEqual(Transaction.objects.count(), 0)
        self.assertEqual(self.private_files(), [])

    def test_nothing_is_saved(self):
        before = Transaction.objects.count()
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(Transaction.objects.count(), before)
        self.assertEqual(self.private_files(), [])

    def test_image_bytes_not_in_response(self):
        image = make_image_bytes()
        upload = SimpleUploadedFile("a.jpg", image, "image/jpeg")
        response = self.post(upload)
        self.assertNotIn(image, response.content)

    def test_extractor_receives_jpeg_and_context(self):
        with mock.patch.object(
            FakeExtractor, "extract", autospec=True, side_effect=FakeExtractor.extract
        ) as extract:
            self.post()
        _, receipt, context = extract.call_args.args
        self.assertEqual(receipt.kind, "image")
        self.assertEqual(receipt.mime_type, "image/jpeg")
        self.assertTrue(receipt.data.startswith(b"\xff\xd8"))
        self.assertEqual(context.categories, tuple(get_category_choices(self.user)))
        self.assertIn(
            (str(self.category.pk), self.category.name, self.category.description),
            context.categories,
        )
        self.assertEqual(context.currency_code, self.currency.code)
        self.assertEqual(context.language, "en")
        self.assertEqual(context.today, timezone.localdate())


class ReceiptParseTagAndCategoryTests(ParseTestBase):
    def test_tags_from_the_merchant_and_the_users_tags(self):
        self.create_tag(name="household")
        data = self.post().json()
        self.assertEqual(data["fields"]["tags"], ["Fake Market", "household"])

    def test_merchant_tag_reuses_the_existing_tag(self):
        self.create_tag(name="FAKE MARKET")
        data = self.post().json()
        self.assertEqual(data["fields"]["tags"], ["FAKE MARKET"])

    def test_tags_off(self):
        self.create_tag(name="household")
        Settings.objects.filter(user=self.user).update(receipt_fill_tags=False)
        with mock.patch.object(
            FakeExtractor, "extract", autospec=True, side_effect=FakeExtractor.extract
        ) as extract:
            data = self.post().json()
        self.assertNotIn("tags", data["fields"])
        context = extract.call_args.args[2]
        self.assertEqual(context.tags, ())
        self.assertFalse(context.fill_tags)
        self.assertTrue(context.categories)

    def test_category_off(self):
        Settings.objects.filter(user=self.user).update(receipt_fill_category=False)
        with mock.patch.object(
            FakeExtractor, "extract", autospec=True, side_effect=FakeExtractor.extract
        ) as extract:
            data = self.post().json()
        self.assertNotIn("category", data["fields"])
        context = extract.call_args.args[2]
        self.assertEqual(context.categories, ())
        self.assertFalse(context.fill_category)
        self.assertEqual(data["fields"]["tags"], ["Fake Market"])

    def test_instructions_reach_the_extractor(self):
        Settings.objects.filter(user=self.user).update(
            receipt_instructions="Write in English."
        )
        with mock.patch.object(
            FakeExtractor, "extract", autospec=True, side_effect=FakeExtractor.extract
        ) as extract:
            self.post()
        self.assertEqual(extract.call_args.args[2].instructions, "Write in English.")

    def test_language_is_the_one_of_the_request(self):
        # The middleware leaves the request language active in this thread.
        self.addCleanup(translation.deactivate)
        with translation.override("bg"):
            url = reverse("transactions:receipt_parse")
        self.assertTrue(url.startswith("/bg/"))
        with mock.patch.object(
            FakeExtractor, "extract", autospec=True, side_effect=FakeExtractor.extract
        ) as extract:
            self.client.post(url, {"receipt": make_upload()})
        self.assertEqual(extract.call_args.args[2].language, "bg")


class ReceiptParseApiTests(ParseTestBase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        token, _ = Token.objects.get_or_create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + token.key)
        self.token_key = token.key
        self.url = reverse("transaction-parse-receipt")

    def post(self, upload=None):
        return self.client.post(
            self.url,
            {"receipt": upload if upload is not None else make_upload()},
            format="multipart",
        )

    def test_url(self):
        self.assertTrue(self.url.endswith("/api/transactions/parse-receipt/"))

    def test_pdf_and_text(self):
        for upload in (make_pdf_upload(), make_text_upload()):
            with self.subTest(name=upload.name):
                response = self.post(upload)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["fields"]["amount"], "12.34")

    def test_success_with_token(self):
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["fields"]["amount"], "12.34")
        self.assertNotIn(self.token_key, response.content.decode())

    def test_unauthenticated(self):
        self.client.credentials()
        self.assertIn(self.post().status_code, (401, 403))

    def test_missing_file(self):
        response = self.client.post(self.url, {}, format="multipart")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "missing_file")

    def test_invalid_image(self):
        upload = SimpleUploadedFile("a.jpg", b"\x89PNG\r\n\x1a\nnope", "image/png")
        response = self.post(upload)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_file")

    @override_settings(RECEIPT_EXTRACTOR_OVERRIDE=None)
    def test_not_configured(self):
        response = self.post()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "not_configured")

    def test_error_mapping(self):
        with mock.patch(
            "contuga.contrib.receipts.parsing.get_extractor",
            side_effect=exceptions.InvalidCredentials("bad key"),
        ):
            response = self.post()
        self.assertEqual(response.status_code, 401)

    @override_settings(RECEIPT_RATE_LIMIT=(1, 3600))
    def test_rate_limit(self):
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(self.post().status_code, 429)

    def test_nothing_is_saved(self):
        self.post()
        self.assertEqual(Transaction.objects.count(), 0)
        self.assertEqual(self.private_files(), [])

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
