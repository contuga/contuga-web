from django.conf import settings
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from .. import constants, documents
from . import base, prompt

MAX_OUTPUT_TOKENS = 2048
VERIFY_MAX_OUTPUT_TOKENS = 32

_BLOCKED_FINISH_REASONS = {
    "SAFETY",
    "RECITATION",
    "BLOCKLIST",
    "PROHIBITED_CONTENT",
    "SPII",
    "IMAGE_SAFETY",
    "IMAGE_PROHIBITED_CONTENT",
}


class GeminiExtractor(base.ReceiptExtractor):
    provider = constants.GEMINI

    def default_model(self):
        return settings.RECEIPT_DEFAULT_MODELS.get(constants.GEMINI, "")

    def _client(self):
        return genai.Client(
            # Always the Gemini Developer API, whatever the environment says.
            enterprise=False,
            api_key=self.api_key,
            http_options=types.HttpOptions(
                timeout=self.timeout * 1000,  # milliseconds
                retry_options=types.HttpRetryOptions(attempts=self.max_retries + 1),
            ),
        )

    def _thinking_config(self):
        # Gemini 3 and later take a thinking level; 2.x models reject it.
        if self.model.startswith("gemini-2"):
            return None
        return types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)

    def _generate(self, contents, config):
        return self._call(
            lambda client: client.models.generate_content(
                model=self.model, contents=contents, config=config
            )
        )

    def _call(self, request):
        if not self.api_key:
            # Without a key the SDK would fall back to the server's environment.
            raise base.missing_key_error()
        try:
            client = self._client()
            try:
                return request(client)
            finally:
                client.close()
        except genai_errors.APIError as e:
            base.log_provider_error(self.provider, e, getattr(e, "code", None))
            raise self._map_api_error(e) from None
        except Exception as e:  # Transport errors aren't wrapped by the SDK.
            base.log_provider_error(self.provider, e)
            if "timeout" in type(e).__name__.lower():
                raise base.timeout_error() from None
            raise base.connection_error() from None

    @staticmethod
    def _map_api_error(error):
        code = getattr(error, "code", None) or 0
        status = (getattr(error, "status", None) or "").upper()
        message = getattr(error, "message", None) or ""
        details = str(getattr(error, "details", "") or "")

        if code in (401, 403) or "API_KEY_INVALID" in details:
            return base.invalid_key_error()
        if code == 404:
            return base.model_not_found_error()
        if code == 429 or status == "RESOURCE_EXHAUSTED":
            return base.rate_limited_error()
        if code == 400 and base.looks_like_image_error(message):
            return base.no_images_error()
        if code >= 500:
            return base.provider_error()
        return base.rejected_request_error()

    def _image_part(self, image_bytes, mime_type):
        return types.Part.from_bytes(data=image_bytes, mime_type=mime_type)

    def _receipt_part(self, receipt):
        """The receipt's own part, separate from the instructions."""
        if receipt.kind == documents.KIND_IMAGE:
            return self._image_part(receipt.data, receipt.mime_type)
        if receipt.kind == documents.KIND_PDF:
            # Inline PDF data: Gemini reads the text and the page images.
            return types.Part.from_bytes(data=receipt.data, mime_type="application/pdf")
        if receipt.kind == documents.KIND_TEXT:
            return types.Part.from_text(text=prompt.receipt_text_block(receipt.text))
        raise base.unsupported_receipt_error()

    def extract(self, receipt, context):
        receipt_part = self._receipt_part(receipt)
        response = self._generate(
            contents=[
                types.Content(
                    role="user",
                    parts=[
                        receipt_part,
                        types.Part.from_text(text=prompt.build_user_prompt(context)),
                    ],
                )
            ],
            config=types.GenerateContentConfig(
                system_instruction=prompt.SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_json_schema=prompt.schema_for(context),
                max_output_tokens=MAX_OUTPUT_TOKENS,
                thinking_config=self._thinking_config(),
            ),
        )
        return prompt.parse_receipt_text(self._response_text(response), context)

    def answer(self, system, text, schema, name):
        response = self._generate(
            contents=[
                types.Content(role="user", parts=[types.Part.from_text(text=text)])
            ],
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_json_schema=schema,
                max_output_tokens=MAX_OUTPUT_TOKENS,
                thinking_config=self._thinking_config(),
            ),
        )
        return self._response_text(response)

    @staticmethod
    def _response_text(response):
        feedback = getattr(response, "prompt_feedback", None)
        if feedback is not None and getattr(feedback, "block_reason", None):
            raise base.refused_error()

        candidates = response.candidates or []
        if not candidates:
            raise base.empty_output_error()

        finish_reason = candidates[0].finish_reason
        finish_name = getattr(finish_reason, "value", finish_reason) or ""
        if finish_name in _BLOCKED_FINISH_REASONS:
            raise base.refused_error()
        if finish_name == "MAX_TOKENS":
            raise base.truncated_error()

        content = candidates[0].content
        parts = (content.parts if content else None) or []
        text = "".join(part.text for part in parts if part.text and not part.thought)
        if not text.strip():
            raise base.empty_output_error()
        return text

    def verify_key(self):
        self._generate(
            contents=[
                types.Content(
                    role="user",
                    parts=[
                        self._image_part(base.test_image(), base.TEST_IMAGE_MIME_TYPE),
                        types.Part.from_text(text=base.VERIFY_PROMPT),
                    ],
                )
            ],
            config=types.GenerateContentConfig(
                max_output_tokens=VERIFY_MAX_OUTPUT_TOKENS,
                thinking_config=self._thinking_config(),
            ),
        )

    def list_models(self):
        def request(client):
            # Iterating the pager fetches every page.
            return [
                model.name.removeprefix("models/")
                for model in client.models.list()
                if model.name and "generateContent" in (model.supported_actions or [])
            ]

        return self.sort_models(self._call(request))
