import base64
import json
import socket
from decimal import Decimal
from unittest import mock

import httpx2
import openai
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from contuga.contrib.ai.exceptions import (
    ExtractionFailed,
    InvalidCredentials,
    RateLimited,
)
from contuga.contrib.ai.providers import openai_compatible

from .. import documents
from ..documents import ReceiptInput
from ..extractors.openai_compatible import OpenAICompatibleExtractor
from ..extractors.prompt import RECEIPT_SCHEMA, SYSTEM_PROMPT, build_schema
from .helpers import make_pdf_bytes
from .utils import (
    API_KEY,
    CATEGORIES,
    CONTEXT,
    CONTEXT_OFF,
    JPEG,
    JPEG_INPUT,
    RECEIPT_JSON,
    RECEIPT_TEXT,
    TEXT_INPUT,
    FakeTransport,
    assert_hints_and_lists,
    assert_lists_omitted,
    json_response,
)

BASE_URL = "https://llm.example.com/v1"
PUBLIC_ADDRINFO = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
PRIVATE_ADDRINFO = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))]


SCHEMA = {
    "type": "object",
    "properties": {"a": {"type": "string"}},
    "required": ["a"],
    "additionalProperties": False,
}


def completion(content, finish_reason="stop", refusal=None):
    return json_response(
        200,
        {
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 0,
            "model": "vision-model",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": content,
                        "refusal": refusal,
                    },
                    "finish_reason": finish_reason,
                }
            ],
        },
    )


def error(status, text="Something went wrong"):
    return json_response(status, {"error": {"message": text, "type": "error"}})


UNSUPPORTED = "response_format type 'json_schema' is not supported"


@override_settings(RECEIPT_ALLOW_PRIVATE_ENDPOINTS=False)
@mock.patch("socket.getaddrinfo", return_value=PUBLIC_ADDRINFO)
class OpenAICompatibleExtractorTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def extractor(
        self, *replies, api_key=API_KEY, model="vision-model", base_url=BASE_URL
    ):
        self.transport = FakeTransport(*replies)
        extractor = OpenAICompatibleExtractor(
            api_key=api_key, model=model, base_url=base_url, transport=self.transport
        )
        extractor.max_retries = 0
        return extractor

    def assert_safe(self, exception):
        self.assertNotIn(API_KEY, str(exception))
        self.assertIsNone(exception.__cause__)
        self.assertTrue(exception.__suppress_context__)

    def test_answer_sends_text_with_its_schema(self, getaddrinfo):
        extractor = self.extractor(completion('{"a": "b"}'))

        self.assertEqual(
            extractor.answer("Be brief.", "Question", SCHEMA, "q"), '{"a": "b"}'
        )
        body = self.transport.json_bodies()[0]
        self.assertEqual(
            body["messages"],
            [
                {"role": "system", "content": "Be brief."},
                {"role": "user", "content": "Question"},
            ],
        )
        self.assertEqual(body["response_format"]["json_schema"]["name"], "q")
        self.assertEqual(body["response_format"]["json_schema"]["schema"], SCHEMA)

    def test_answer_cut_short(self, getaddrinfo):
        extractor = self.extractor(completion('{"a": ', finish_reason="length"))

        with self.assertRaises(ExtractionFailed):
            extractor.answer("Be brief.", "Question", SCHEMA, "q")

    def test_an_empty_answer(self, getaddrinfo):
        extractor = self.extractor(completion("  "))

        with self.assertRaises(ExtractionFailed):
            extractor.answer("Be brief.", "Question", SCHEMA, "q")

    def test_extract_builds_the_request(self, getaddrinfo):
        extractor = self.extractor(completion(json.dumps(RECEIPT_JSON)))
        parsed = extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertEqual(parsed.total, Decimal("45.9"))
        self.assertEqual(parsed.merchant, "Kaufland")

        request = self.transport.requests[0]
        self.assertEqual(str(request.url), BASE_URL + "/chat/completions")
        self.assertEqual(request.headers["authorization"], f"Bearer {API_KEY}")
        self.assertNotIn("openai-organization", request.headers)
        self.assertNotIn("openai-project", request.headers)

        body = json.loads(request.content)
        self.assertEqual(body["model"], "vision-model")
        self.assertNotIn("max_tokens", body)
        self.assertEqual(
            body["messages"][0], {"role": "system", "content": SYSTEM_PROMPT}
        )
        text, image = body["messages"][1]["content"]
        self.assertIn(CATEGORIES[0][1], text["text"])
        self.assertEqual(image["type"], "image_url")
        prefix = "data:image/jpeg;base64,"
        self.assertTrue(image["image_url"]["url"].startswith(prefix))
        self.assertEqual(
            base64.b64decode(image["image_url"]["url"][len(prefix) :]), JPEG
        )
        self.assertEqual(
            body["response_format"],
            {
                "type": "json_schema",
                "json_schema": {
                    "name": "receipt",
                    "schema": RECEIPT_SCHEMA,
                    "strict": True,
                },
            },
        )

    def test_request_includes_hints_lists_and_instructions(self, getaddrinfo):
        extractor = self.extractor(completion(json.dumps(RECEIPT_JSON)))
        parsed = extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertEqual(parsed.merchant_tag, "Kaufland")
        self.assertEqual(parsed.tags, ("household",))

        body = self.transport.json_bodies()[0]
        self.assertEqual(
            body["messages"][0], {"role": "system", "content": SYSTEM_PROMPT}
        )
        assert_hints_and_lists(self, body["messages"][1]["content"][0]["text"])

    def test_request_omits_lists_and_fields_when_settings_are_off(self, getaddrinfo):
        extractor = self.extractor(completion(json.dumps(RECEIPT_JSON)))
        parsed = extractor.extract(JPEG_INPUT, CONTEXT_OFF)
        self.assertIsNone(parsed.category_id)
        self.assertIsNone(parsed.merchant_tag)
        self.assertEqual(parsed.tags, ())

        body = self.transport.json_bodies()[0]
        schema = body["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema, build_schema(False, False))
        self.assertNotIn("category_id", schema["properties"])
        assert_lists_omitted(self, body["messages"][1]["content"][0]["text"])

    def test_blank_key_sends_placeholder(self, getaddrinfo):
        extractor = self.extractor(completion(json.dumps(RECEIPT_JSON)), api_key="")
        extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertEqual(
            self.transport.requests[0].headers["authorization"], "Bearer not-needed"
        )

    @mock.patch.dict(
        "os.environ", {"OPENAI_ORG_ID": "org-server", "OPENAI_PROJECT_ID": "p"}
    )
    def test_server_org_and_project_are_not_sent(self, getaddrinfo):
        extractor = self.extractor(completion(json.dumps(RECEIPT_JSON)))
        extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertNotIn("openai-organization", self.transport.requests[0].headers)
        self.assertNotIn("openai-project", self.transport.requests[0].headers)

    def test_fallback_to_json_object_then_none(self, getaddrinfo):
        fenced = "Here it is:\n```json\n" + json.dumps(RECEIPT_JSON) + "\n```"
        extractor = self.extractor(
            error(400, UNSUPPORTED),
            error(400, "response_format json_object is not supported"),
            completion(fenced),
        )
        parsed = extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertEqual(parsed.merchant, "Kaufland")

        formats = [body.get("response_format") for body in self.transport.json_bodies()]
        self.assertEqual(formats[0]["type"], "json_schema")
        self.assertEqual(formats[1], {"type": "json_object"})
        self.assertIsNone(formats[2])

    def test_working_mode_is_cached_and_reused(self, getaddrinfo):
        extractor = self.extractor(
            error(422, UNSUPPORTED),
            completion(json.dumps(RECEIPT_JSON)),
            completion(json.dumps(RECEIPT_JSON)),
        )
        extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertEqual(extractor._cached_mode(), openai_compatible.MODE_JSON_OBJECT)

        # A new extractor for the same base URL and model skips json_schema.
        second = OpenAICompatibleExtractor(
            api_key=API_KEY,
            model="vision-model",
            base_url=BASE_URL,
            transport=self.transport,
        )
        second.extract(JPEG_INPUT, CONTEXT)
        formats = [body.get("response_format") for body in self.transport.json_bodies()]
        self.assertEqual(
            [f["type"] for f in formats], ["json_schema", "json_object", "json_object"]
        )

        # ...but another model on the same server starts from the top.
        other = OpenAICompatibleExtractor(
            api_key=API_KEY, model="other-model", base_url=BASE_URL
        )
        self.assertIsNone(other._cached_mode())

    def test_cached_mode_falls_further_back_if_it_stops_working(self, getaddrinfo):
        extractor = self.extractor(
            error(400, "response_format is not supported"),
            completion(json.dumps(RECEIPT_JSON)),
        )
        cache.set(extractor._mode_cache_key(), openai_compatible.MODE_JSON_OBJECT)
        extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertEqual(extractor._cached_mode(), openai_compatible.MODE_NONE)
        self.assertEqual(len(self.transport.requests), 2)

    def test_bad_request_without_response_format_is_an_error(self, getaddrinfo):
        extractor = self.extractor(error(400), error(400), error(400))
        with self.assertRaises(ExtractionFailed):
            extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertEqual(len(self.transport.requests), 3)
        self.assertIsNone(extractor._cached_mode())

    def test_other_sdk_errors_are_provider_errors(self, getaddrinfo):
        extractor = self.extractor()
        with mock.patch.object(
            extractor, "_client", side_effect=openai.OpenAIError(API_KEY)
        ):
            with self.assertRaises(ExtractionFailed) as cm:
                extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertIn("returned an error", str(cm.exception))
        self.assert_safe(cm.exception)

    def test_a_reply_without_choices_is_an_error(self, getaddrinfo):
        extractor = self.extractor(
            json_response(
                200,
                {
                    "id": "chatcmpl-1",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "vision-model",
                    "choices": [],
                },
            )
        )
        with self.assertRaises(ExtractionFailed):
            extractor.extract(JPEG_INPUT, CONTEXT)

    def test_image_errors_stop_the_fallback(self, getaddrinfo):
        extractor = self.extractor(
            error(400, "This model does not support image input")
        )
        with self.assertRaises(InvalidCredentials) as cm:
            extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertIn("doesn't accept images", str(cm.exception))
        self.assertEqual(len(self.transport.requests), 1)

    def test_length_errors_stop_the_fallback(self, getaddrinfo):
        extractor = self.extractor(error(400, "maximum context length exceeded"))
        with self.assertRaises(ExtractionFailed) as cm:
            extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertIn("too long", str(cm.exception))
        self.assertEqual(len(self.transport.requests), 1)

    def test_base_url_is_checked_before_every_request(self, getaddrinfo):
        events = []

        def validate(url):
            events.append(("validate", url))

        def reply(content):
            def handler(request):
                events.append(("request", str(request.url)))
                return content

            return handler

        extractor = self.extractor(
            reply(error(400, UNSUPPORTED)),
            reply(completion(json.dumps(RECEIPT_JSON))),
        )
        with mock.patch.object(
            openai_compatible, "validate_base_url", side_effect=validate
        ):
            extractor.extract(JPEG_INPUT, CONTEXT)

        url = BASE_URL + "/chat/completions"
        self.assertEqual(
            events,
            [
                ("validate", BASE_URL),
                ("request", url),
                ("validate", BASE_URL),
                ("request", url),
            ],
        )

    def test_private_address_is_rejected_without_a_request(self, getaddrinfo):
        getaddrinfo.return_value = PRIVATE_ADDRINFO
        extractor = self.extractor()
        with self.assertRaises(InvalidCredentials):
            extractor.extract(JPEG_INPUT, CONTEXT)
        with self.assertRaises(InvalidCredentials):
            extractor.verify_key()
        self.assertEqual(self.transport.requests, [])

    def test_rebinding_between_requests_is_caught(self, getaddrinfo):
        getaddrinfo.side_effect = [PUBLIC_ADDRINFO, PRIVATE_ADDRINFO]
        extractor = self.extractor(error(400, UNSUPPORTED))
        with self.assertRaises(InvalidCredentials):
            extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertEqual(len(self.transport.requests), 1)

    def test_redirects_are_not_followed(self, getaddrinfo):
        redirect = httpx2.Response(
            302,
            headers={"location": "http://169.254.169.254/latest/meta-data/"},
        )
        extractor = self.extractor(redirect)
        with self.assertRaises(ExtractionFailed):
            extractor.extract(JPEG_INPUT, CONTEXT)
        self.assertEqual(len(self.transport.requests), 1)

    def test_auth_errors(self, getaddrinfo):
        for status in (401, 403):
            with self.subTest(status=status):
                extractor = self.extractor(
                    error(status, f"Incorrect API key provided: {API_KEY}")
                )
                with self.assertRaises(InvalidCredentials) as cm:
                    extractor.extract(JPEG_INPUT, CONTEXT)
                self.assert_safe(cm.exception)

    def test_model_not_found(self, getaddrinfo):
        with self.assertRaises(InvalidCredentials):
            self.extractor(error(404)).extract(JPEG_INPUT, CONTEXT)

    def test_rate_limited(self, getaddrinfo):
        with self.assertRaises(RateLimited) as cm:
            self.extractor(error(429)).extract(JPEG_INPUT, CONTEXT)
        self.assert_safe(cm.exception)
        self.assertEqual(cm.exception.status, 429)

    def test_server_error_timeout_and_connection_errors(self, getaddrinfo):
        for reply in (
            error(500),
            error(503),
            httpx2.ReadTimeout("timed out"),
            httpx2.ConnectError("refused"),
        ):
            with self.subTest(reply=reply):
                extractor = self.extractor(reply)
                with self.assertRaises(ExtractionFailed) as cm:
                    extractor.extract(JPEG_INPUT, CONTEXT)
                self.assert_safe(cm.exception)

    def test_bad_output(self, getaddrinfo):
        for reply in (
            completion("Sorry, no JSON today"),
            completion(None),
            completion('{"merchant": "x"', finish_reason="length"),
            completion(None, refusal="I can't help with that"),
            completion("{}", finish_reason="content_filter"),
        ):
            with self.subTest(reply=reply):
                with self.assertRaises(ExtractionFailed):
                    self.extractor(reply).extract(JPEG_INPUT, CONTEXT)

    def test_logs_contain_no_key_or_body(self, getaddrinfo):
        extractor = self.extractor(error(401, f"Incorrect API key provided: {API_KEY}"))
        with self.assertLogs("contuga.ai", "WARNING") as logs:
            with self.assertRaises(InvalidCredentials):
                extractor.extract(JPEG_INPUT, CONTEXT)
        output = "\n".join(logs.output)
        self.assertNotIn(API_KEY, output)
        self.assertNotIn("Incorrect", output)

    def test_model_is_required(self, getaddrinfo):
        extractor = self.extractor(model="")
        with self.assertRaises(InvalidCredentials):
            extractor.verify_key()
        self.assertEqual(self.transport.requests, [])

    def test_verify_key_sends_a_test_image(self, getaddrinfo):
        extractor = self.extractor(completion("OK"))
        extractor.verify_key()
        body = self.transport.json_bodies()[0]
        self.assertNotIn("response_format", body)
        image = body["messages"][0]["content"][1]
        self.assertTrue(image["image_url"]["url"].startswith("data:image/png;base64,"))

    def test_verify_key_non_vision_model(self, getaddrinfo):
        extractor = self.extractor(
            error(
                400,
                "Invalid content type. image_url is only supported by certain models.",
            )
        )
        with self.assertRaises(InvalidCredentials) as cm:
            extractor.verify_key()
        self.assertEqual(str(cm.exception), "This model doesn't accept images.")

    def test_verify_key_rejected(self, getaddrinfo):
        with self.assertRaises(InvalidCredentials):
            self.extractor(error(401)).verify_key()

    # --- PDF and text receipts --------------------------------------------

    def test_pdf_text_layer_is_sent_as_text(self, getaddrinfo):
        receipt = ReceiptInput(
            kind="pdf", data=make_pdf_bytes(lines=("Kaufland", "TOTAL 45.90"))
        )
        extractor = self.extractor(completion(json.dumps(RECEIPT_JSON)))
        parsed = extractor.extract(receipt, CONTEXT)
        self.assertEqual(parsed.total, Decimal("45.9"))

        body = self.transport.json_bodies()[0]
        self.assertEqual(
            body["messages"][0], {"role": "system", "content": SYSTEM_PROMPT}
        )
        instructions, text = body["messages"][1]["content"]
        assert_hints_and_lists(self, instructions["text"])
        self.assertEqual(
            text,
            {
                "type": "text",
                "text": "<receipt_text>\nKaufland\nTOTAL 45.90\n</receipt_text>",
            },
        )
        # Neither the PDF bytes nor a file part are sent.
        self.assertNotIn("image_url", json.dumps(body))
        self.assertNotIn('"file"', json.dumps(body))

    def test_scanned_pdf_is_sent_as_page_images(self, getaddrinfo):
        receipt = ReceiptInput(kind="pdf", data=make_pdf_bytes(lines=(), pages=2))
        extractor = self.extractor(completion(json.dumps(RECEIPT_JSON)))
        extractor.extract(receipt, CONTEXT)

        instructions, *pages = self.transport.json_bodies()[0]["messages"][1]["content"]
        self.assertEqual(instructions["type"], "text")
        self.assertEqual(len(pages), 2)
        for page in pages:
            self.assertEqual(page["type"], "image_url")
            self.assertTrue(
                page["image_url"]["url"].startswith("data:image/jpeg;base64,")
            )

    def test_unrenderable_pdf_without_text_asks_for_a_photo(self, getaddrinfo):
        receipt = ReceiptInput(kind="pdf", data=make_pdf_bytes(lines=()))
        extractor = self.extractor()
        with mock.patch.object(documents, "render_pdf_pages", return_value=[]):
            with self.assertRaises(ExtractionFailed) as cm:
                extractor.extract(receipt, CONTEXT)
        self.assertIn("photo or a screenshot", str(cm.exception))
        self.assertEqual(self.transport.requests, [])

    def test_whitespace_only_text_layer_falls_back_to_page_images(self, getaddrinfo):
        receipt = ReceiptInput(kind="pdf", data=make_pdf_bytes())
        extractor = self.extractor(completion(json.dumps(RECEIPT_JSON)))
        with mock.patch.object(documents, "extract_pdf_text", return_value=" \n\t "):
            extractor.extract(receipt, CONTEXT)

        _, page = self.transport.json_bodies()[0]["messages"][1]["content"]
        self.assertEqual(page["type"], "image_url")

    def test_text_is_sent_as_text(self, getaddrinfo):
        extractor = self.extractor(completion(json.dumps(RECEIPT_JSON)))
        extractor.extract(TEXT_INPUT, CONTEXT)

        instructions, text = self.transport.json_bodies()[0]["messages"][1]["content"]
        self.assertEqual(
            text,
            {
                "type": "text",
                "text": "<receipt_text>\n" + RECEIPT_TEXT + "\n</receipt_text>",
            },
        )
        self.assertNotIn(RECEIPT_TEXT, instructions["text"])
