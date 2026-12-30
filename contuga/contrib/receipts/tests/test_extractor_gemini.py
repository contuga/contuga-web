import json
from decimal import Decimal
from unittest import mock

import httpx2
from django.test import SimpleTestCase, override_settings
from google.genai import errors as genai_errors
from google.genai import types

from contuga.contrib.ai.exceptions import (
    ExtractionFailed,
    InvalidCredentials,
    NotConfigured,
    RateLimited,
)

from ..extractors.gemini import GeminiExtractor
from ..extractors.prompt import RECEIPT_SCHEMA, SYSTEM_PROMPT, build_schema
from .utils import (
    API_KEY,
    CATEGORIES,
    CONTEXT,
    CONTEXT_OFF,
    JPEG,
    JPEG_INPUT,
    PDF,
    PDF_INPUT,
    RECEIPT_JSON,
    RECEIPT_TEXT,
    TEXT_INPUT,
    assert_hints_and_lists,
    assert_lists_omitted,
)

SCHEMA = {
    "type": "object",
    "properties": {"a": {"type": "string"}},
    "required": ["a"],
    "additionalProperties": False,
}


def response(
    text, finish_reason=types.FinishReason.STOP, block_reason=None, thought=None
):
    parts = [types.Part(text=thought, thought=True)] if thought else []
    parts.append(types.Part(text=text))
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(role="model", parts=parts),
                finish_reason=finish_reason,
            )
        ],
        prompt_feedback=(
            types.GenerateContentResponsePromptFeedback(block_reason=block_reason)
            if block_reason
            else None
        ),
    )


def api_error(code, status, message="Something went wrong", details=None):
    body = {"error": {"code": code, "status": status, "message": message}}
    if details:
        body["error"]["details"] = details
    cls = genai_errors.ClientError if code < 500 else genai_errors.ServerError
    return cls(code, body)


@override_settings(RECEIPT_DEFAULT_MODELS={"gemini": "gemini-3.5-flash-lite"})
class GeminiExtractorTests(SimpleTestCase):
    def setUp(self):
        patcher = mock.patch("contuga.contrib.ai.providers.gemini.genai.Client")
        self.client_class = patcher.start()
        self.addCleanup(patcher.stop)
        self.generate = self.client_class.return_value.models.generate_content

    def extract(self, context=CONTEXT, **kwargs):
        extractor = GeminiExtractor(api_key=API_KEY, **kwargs)
        return extractor.extract(JPEG_INPUT, context)

    def assert_safe(self, exception):
        self.assertNotIn(API_KEY, str(exception))
        self.assertIsNone(exception.__cause__)
        self.assertTrue(exception.__suppress_context__)

    def test_answer_sends_text_with_its_schema(self):
        self.generate.return_value = response('{"a": "b"}')
        extractor = GeminiExtractor(api_key=API_KEY)

        self.assertEqual(
            extractor.answer("Be brief.", "Question", SCHEMA, "q"), '{"a": "b"}'
        )
        kwargs = self.generate.call_args.kwargs
        self.assertEqual(kwargs["config"].system_instruction, "Be brief.")
        self.assertEqual(kwargs["config"].response_json_schema, SCHEMA)
        self.assertEqual(kwargs["contents"][0].parts[0].text, "Question")

    def test_answer_refused(self):
        self.generate.return_value = response("", block_reason="SAFETY")

        with self.assertRaises(ExtractionFailed):
            GeminiExtractor(api_key=API_KEY).answer(
                "Be brief.", "Question", SCHEMA, "q"
            )

    def test_an_empty_answer(self):
        self.generate.return_value = response("  ")

        with self.assertRaises(ExtractionFailed):
            GeminiExtractor(api_key=API_KEY).answer(
                "Be brief.", "Question", SCHEMA, "q"
            )

    def test_extract_builds_the_request(self):
        self.generate.return_value = response(json.dumps(RECEIPT_JSON))
        parsed = self.extract()
        self.assertEqual(parsed.total, Decimal("45.9"))
        self.assertEqual(parsed.merchant, "Kaufland")

        client_kwargs = self.client_class.call_args.kwargs
        self.assertEqual(client_kwargs["api_key"], API_KEY)
        self.assertIs(client_kwargs["enterprise"], False)
        self.assertEqual(client_kwargs["http_options"].timeout, 30000)
        self.assertEqual(client_kwargs["http_options"].retry_options.attempts, 1)

        kwargs = self.generate.call_args.kwargs
        self.assertEqual(kwargs["model"], "gemini-3.5-flash-lite")
        config = kwargs["config"]
        self.assertEqual(config.response_mime_type, "application/json")
        self.assertEqual(config.response_json_schema, RECEIPT_SCHEMA)
        self.assertEqual(config.system_instruction, SYSTEM_PROMPT)
        self.assertEqual(config.thinking_config.thinking_level, types.ThinkingLevel.LOW)

        image, text = kwargs["contents"][0].parts
        self.assertEqual(image.inline_data.data, JPEG)
        self.assertEqual(image.inline_data.mime_type, "image/jpeg")
        self.assertIn(CATEGORIES[0][1], text.text)
        self.client_class.return_value.close.assert_called_once()

    def test_request_includes_hints_lists_and_instructions(self):
        self.generate.return_value = response(json.dumps(RECEIPT_JSON))
        parsed = self.extract()
        self.assertEqual(parsed.merchant_tag, "Kaufland")
        self.assertEqual(parsed.tags, ("household",))

        kwargs = self.generate.call_args.kwargs
        self.assertEqual(kwargs["config"].response_json_schema, RECEIPT_SCHEMA)
        assert_hints_and_lists(self, kwargs["contents"][0].parts[1].text)

    def test_request_omits_lists_and_fields_when_settings_are_off(self):
        self.generate.return_value = response(json.dumps(RECEIPT_JSON))
        parsed = self.extract(CONTEXT_OFF)
        self.assertIsNone(parsed.category_id)
        self.assertIsNone(parsed.merchant_tag)
        self.assertEqual(parsed.tags, ())

        kwargs = self.generate.call_args.kwargs
        schema = kwargs["config"].response_json_schema
        self.assertEqual(schema, build_schema(False, False))
        self.assertNotIn("category_id", schema["properties"])
        assert_lists_omitted(self, kwargs["contents"][0].parts[1].text)

    def test_gemini_2_models_get_no_thinking_level(self):
        self.generate.return_value = response(json.dumps(RECEIPT_JSON))
        self.extract(model="gemini-2.5-flash-lite")
        config = self.generate.call_args.kwargs["config"]
        self.assertEqual(
            self.generate.call_args.kwargs["model"], "gemini-2.5-flash-lite"
        )
        self.assertIsNone(config.thinking_config)

    def test_thought_parts_are_ignored(self):
        self.generate.return_value = response(
            json.dumps(RECEIPT_JSON), thought="Let me think {about it}"
        )
        self.assertEqual(self.extract().merchant, "Kaufland")

    def test_auth_errors(self):
        for error in (
            api_error(401, "UNAUTHENTICATED", f"bad key {API_KEY}"),
            api_error(403, "PERMISSION_DENIED"),
            api_error(
                400,
                "INVALID_ARGUMENT",
                "API key not valid. Please pass a valid API key.",
                details=[{"reason": "API_KEY_INVALID"}],
            ),
        ):
            with self.subTest(error=error.code):
                self.generate.side_effect = error
                with self.assertRaises(InvalidCredentials) as cm:
                    self.extract()
                self.assert_safe(cm.exception)

    def test_model_not_found(self):
        self.generate.side_effect = api_error(404, "NOT_FOUND")
        with self.assertRaises(InvalidCredentials):
            self.extract()

    def test_rate_limited(self):
        self.generate.side_effect = api_error(429, "RESOURCE_EXHAUSTED")
        with self.assertRaises(RateLimited) as cm:
            self.extract()
        self.assert_safe(cm.exception)
        self.assertEqual(cm.exception.status, 429)

    def test_server_error_timeout_and_connection_errors(self):
        for error in (
            api_error(500, "INTERNAL"),
            api_error(503, "UNAVAILABLE"),
            httpx2.ReadTimeout("timed out"),
            httpx2.ConnectError("refused"),
        ):
            with self.subTest(error=error):
                self.generate.side_effect = error
                with self.assertRaises(ExtractionFailed) as cm:
                    self.extract()
                self.assert_safe(cm.exception)

    def test_other_client_errors_are_rejected_requests(self):
        self.generate.side_effect = api_error(400, "INVALID_ARGUMENT", "Bad field")
        with self.assertRaises(ExtractionFailed) as cm:
            self.extract()
        self.assertEqual(str(cm.exception), "The provider rejected the request.")
        self.assert_safe(cm.exception)

    def test_timeout_message(self):
        self.generate.side_effect = httpx2.ReadTimeout("timed out")
        with self.assertRaises(ExtractionFailed) as cm:
            self.extract()
        self.assertIn("too long", str(cm.exception))

    def test_bad_output(self):
        for reply in (
            response("not json"),
            response('{"merchant": ', finish_reason=types.FinishReason.MAX_TOKENS),
            response("{}", finish_reason=types.FinishReason.SAFETY),
            response("{}", block_reason=types.BlockedReason.PROHIBITED_CONTENT),
            types.GenerateContentResponse(candidates=[]),
        ):
            with self.subTest(reply=reply):
                self.generate.side_effect = None
                self.generate.return_value = reply
                with self.assertRaises(ExtractionFailed):
                    self.extract()

    def test_logs_contain_no_key_or_body(self):
        self.generate.side_effect = api_error(
            401, "UNAUTHENTICATED", f"bad key {API_KEY}"
        )
        with self.assertLogs("contuga.ai", "WARNING") as logs:
            with self.assertRaises(InvalidCredentials):
                self.extract()
        output = "\n".join(logs.output)
        self.assertIn("status=401", output)
        self.assertNotIn(API_KEY, output)
        self.assertNotIn("bad key", output)

    def test_missing_key_never_falls_back_to_the_environment(self):
        with self.assertRaises(NotConfigured):
            GeminiExtractor(api_key="").verify_key()
        self.client_class.assert_not_called()

    def test_verify_key_sends_a_test_image(self):
        self.generate.return_value = response("OK")
        GeminiExtractor(api_key=API_KEY).verify_key()
        image, text = self.generate.call_args.kwargs["contents"][0].parts
        self.assertEqual(image.inline_data.mime_type, "image/png")
        self.assertTrue(image.inline_data.data.startswith(b"\x89PNG"))

    def test_verify_key_non_vision_model(self):
        self.generate.side_effect = api_error(
            400,
            "INVALID_ARGUMENT",
            "Image input modality is not enabled for this model",
        )
        with self.assertRaises(InvalidCredentials) as cm:
            GeminiExtractor(api_key=API_KEY).verify_key()
        self.assertEqual(str(cm.exception), "This model doesn't accept images.")

    # --- PDF and text receipts --------------------------------------------

    def test_pdf_is_sent_inline(self):
        self.generate.return_value = response(json.dumps(RECEIPT_JSON))
        parsed = GeminiExtractor(api_key=API_KEY).extract(PDF_INPUT, CONTEXT)
        self.assertEqual(parsed.total, Decimal("45.9"))

        kwargs = self.generate.call_args.kwargs
        self.assertEqual(kwargs["config"].system_instruction, SYSTEM_PROMPT)
        self.assertEqual(kwargs["config"].response_json_schema, RECEIPT_SCHEMA)
        document, text = kwargs["contents"][0].parts
        self.assertEqual(document.inline_data.mime_type, "application/pdf")
        self.assertEqual(document.inline_data.data, PDF)
        assert_hints_and_lists(self, text.text)

    def test_text_is_sent_as_its_own_text_part(self):
        self.generate.return_value = response(json.dumps(RECEIPT_JSON))
        GeminiExtractor(api_key=API_KEY).extract(TEXT_INPUT, CONTEXT)

        receipt, instructions = self.generate.call_args.kwargs["contents"][0].parts
        self.assertIsNone(receipt.inline_data)
        self.assertEqual(
            receipt.text, "<receipt_text>\n" + RECEIPT_TEXT + "\n</receipt_text>"
        )
        self.assertNotIn(RECEIPT_TEXT, instructions.text)
        assert_hints_and_lists(self, instructions.text)
