import base64
import hashlib

import httpx2
import openai
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from .. import constants, documents
from ..exceptions import ExtractionFailed, InvalidCredentials
from ..url_safety import validate_base_url
from . import base, prompt

# Structured output modes, from most to least reliable. Not every
# OpenAI-compatible server supports `json_schema` or even `json_object`.
MODE_JSON_SCHEMA = "json_schema"
MODE_JSON_OBJECT = "json_object"
MODE_NONE = "none"
MODES = (MODE_JSON_SCHEMA, MODE_JSON_OBJECT, MODE_NONE)

MODE_CACHE_TIMEOUT = 60 * 60 * 24


class _UnsupportedMode(Exception):
    pass


class OpenAICompatibleExtractor(base.ReceiptExtractor):
    """Any server that implements OpenAI's Chat Completions API.

    No token limit is sent: OpenAI's reasoning models reject `max_tokens`
    and other servers don't know `max_completion_tokens`. The answer is a
    short JSON object either way.
    """

    provider = constants.OPENAI_COMPATIBLE

    # --- Client ------------------------------------------------------------

    def _check_base_url(self):
        # Re-checked before every request: the host may now resolve to a
        # private address (DNS rebinding).
        try:
            validate_base_url(self.base_url)
        except ValidationError as e:
            raise InvalidCredentials(
                " ".join(e.messages) or _("The base URL is not allowed.")
            ) from None

    def _client(self):
        http_client = httpx2.Client(
            # A redirect could point at an internal address that skipped the
            # base URL check, so redirects are never followed.
            follow_redirects=False,
            timeout=self.timeout,
            transport=self.transport,
        )
        client = openai.OpenAI(
            base_url=self.base_url,
            # Local servers such as Ollama need no key, but the SDK requires
            # one (and would otherwise read OPENAI_API_KEY from the server).
            api_key=self.api_key or "not-needed",
            timeout=self.timeout,
            max_retries=self.max_retries,
            http_client=http_client,
        )
        # Don't send the server's OPENAI_ORG_ID / OPENAI_PROJECT_ID to a
        # user-chosen endpoint.
        client.organization = None
        client.project = None
        return client

    def _create(self, allow_mode_fallback=False, **kwargs):
        if not self.model:
            raise InvalidCredentials(_("The model is required for this provider."))
        return self._call(
            lambda client: client.chat.completions.create(model=self.model, **kwargs),
            allow_mode_fallback=allow_mode_fallback,
        )

    def _call(self, request, allow_mode_fallback=False):
        self._check_base_url()
        try:
            with self._client() as client:
                return request(client)
        except openai.APITimeoutError as e:
            base.log_provider_error(self.provider, e)
            raise base.timeout_error() from None
        except openai.APIConnectionError as e:
            base.log_provider_error(self.provider, e)
            raise base.connection_error() from None
        except openai.APIStatusError as e:
            base.log_provider_error(self.provider, e, e.status_code)
            if (
                allow_mode_fallback
                and e.status_code in (400, 422)
                and not base.looks_like_image_error(e.message)
                and not base.looks_like_length_error(e.message)
            ):
                # Most likely the server doesn't support this response_format.
                raise _UnsupportedMode() from None
            raise self._map_status_error(e) from None
        except openai.OpenAIError as e:
            base.log_provider_error(self.provider, e)
            raise base.provider_error() from None

    @staticmethod
    def _map_status_error(error):
        status = error.status_code
        if status in (401, 403):
            return base.invalid_key_error()
        if status == 404:
            return base.model_not_found_error()
        if status == 429:
            return base.rate_limited_error()
        if status in (400, 422) and base.looks_like_image_error(error.message):
            return base.no_images_error()
        if status in (400, 422) and base.looks_like_length_error(error.message):
            return base.too_long_error()
        if status >= 500:
            return base.provider_error()
        # Includes 3xx: redirects aren't followed.
        return base.rejected_request_error()

    # --- Structured output fallback ------------------------------------------

    def _mode_cache_key(self):
        digest = hashlib.sha256(f"{self.base_url}\n{self.model}".encode()).hexdigest()
        return f"receipts:openai-compatible-mode:{digest}"

    def _cached_mode(self):
        mode = cache.get(self._mode_cache_key())
        return mode if mode in MODES else None

    @staticmethod
    def _response_format(mode, schema, name=prompt.SCHEMA_NAME):
        if mode == MODE_JSON_SCHEMA:
            return {
                "type": "json_schema",
                "json_schema": {
                    "name": name,
                    "schema": schema,
                    "strict": True,
                },
            }
        if mode == MODE_JSON_OBJECT:
            return {"type": "json_object"}
        return None

    def _create_with_mode(self, mode, schema, name=prompt.SCHEMA_NAME, **kwargs):
        response_format = self._response_format(mode, schema, name)
        if response_format is not None:
            kwargs["response_format"] = response_format
        return self._create(allow_mode_fallback=mode != MODE_NONE, **kwargs)

    def _create_with_fallback(self, schema, name=prompt.SCHEMA_NAME, **kwargs):
        cached = self._cached_mode()
        modes = MODES[MODES.index(cached) :] if cached else MODES
        for mode in modes:
            try:
                completion = self._create_with_mode(mode, schema, name, **kwargs)
            except _UnsupportedMode:
                continue
            if mode != cached:
                cache.set(self._mode_cache_key(), mode, MODE_CACHE_TIMEOUT)
            return completion
        # Unreachable: MODE_NONE never raises _UnsupportedMode.
        raise base.rejected_request_error()

    # --- Public API ------------------------------------------------------------

    @staticmethod
    def _image_part(image_bytes, mime_type):
        data = base64.b64encode(image_bytes).decode("ascii")
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{mime_type};base64,{data}"},
        }

    @staticmethod
    def _text_part(text):
        return {"type": "text", "text": prompt.receipt_text_block(text)}

    def _receipt_parts(self, receipt):
        """The receipt's own content parts, separate from the instructions.

        Support for PDF input varies between servers, so a PDF is sent as its
        text layer, or as page images when it has none (a scan).
        """
        if receipt.kind == documents.KIND_IMAGE:
            return [self._image_part(receipt.data, receipt.mime_type)]
        if receipt.kind == documents.KIND_PDF:
            text = documents.extract_pdf_text(receipt.data)
            if text.strip():
                return [self._text_part(text)]
            pages = documents.render_pdf_pages(receipt.data)
            if not pages:
                raise ExtractionFailed(
                    _(
                        "This PDF can't be read. Upload a photo or a screenshot "
                        "of the receipt instead."
                    )
                )
            return [self._image_part(page, "image/jpeg") for page in pages]
        if receipt.kind == documents.KIND_TEXT:
            return [self._text_part(receipt.text)]
        raise base.unsupported_receipt_error()

    def extract(self, receipt, context):
        receipt_parts = self._receipt_parts(receipt)
        completion = self._create_with_fallback(
            prompt.schema_for(context),
            messages=[
                {"role": "system", "content": prompt.SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt.build_user_prompt(context)},
                        *receipt_parts,
                    ],
                },
            ],
        )

        return prompt.parse_receipt_text(self._content(completion), context)

    def answer(self, system, text, schema, name):
        completion = self._create_with_fallback(
            schema,
            name,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": text},
            ],
        )
        return self._content(completion)

    @staticmethod
    def _content(completion):
        choices = completion.choices or []
        if not choices:
            raise base.empty_output_error()
        choice = choices[0]
        message = choice.message
        if (
            getattr(message, "refusal", None)
            or choice.finish_reason == "content_filter"
        ):
            raise base.refused_error()
        if choice.finish_reason == "length":
            raise base.truncated_error()
        content = message.content if message else None
        if not isinstance(content, str) or not content.strip():
            raise base.empty_output_error()
        return content

    def verify_key(self):
        self._create(
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": base.VERIFY_PROMPT},
                        self._image_part(base.test_image(), base.TEST_IMAGE_MIME_TYPE),
                    ],
                }
            ],
        )

    def list_models(self):
        # GET {base_url}/models. Same URL check, no redirects, no env fallbacks.
        ids = self._call(lambda client: [model.id for model in client.models.list()])
        return self.sort_models(ids)
