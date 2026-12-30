import base64

import anthropic
from django.conf import settings

from .. import constants
from . import base

# Thinking tokens count towards max_tokens on models that think by default
# (Claude Haiku 5.5 does), so leave room above the ~200 token JSON answer.
MAX_TOKENS = 2048
VERIFY_MAX_TOKENS = 32

# Older models that reject `output_config.effort`. Everything newer accepts it.
_NO_EFFORT_PREFIXES = ("claude-3", "claude-haiku-4-5", "claude-sonnet-4-5")

_SUPPORTED_MEDIA_TYPES = ("image/jpeg", "image/png", "image/gif", "image/webp")


class ClaudeProvider(base.Provider):
    provider = constants.CLAUDE

    def default_model(self):
        return settings.RECEIPT_DEFAULT_MODELS.get(constants.CLAUDE, "")

    def _client(self):
        http_client = None
        if self.transport is not None:
            http_client = anthropic.DefaultHttpxClient(transport=self.transport)
        return anthropic.Anthropic(
            api_key=self.api_key,
            timeout=self.timeout,
            max_retries=self.max_retries,
            http_client=http_client,
        )

    def _output_config(self, schema=None):
        config = {}
        if not self.model.startswith(_NO_EFFORT_PREFIXES):
            # Nothing we ask needs deep reasoning.
            config["effort"] = "low"
        if schema is not None:
            config["format"] = {"type": "json_schema", "schema": schema}
        return config

    @staticmethod
    def _image_block(image_bytes, mime_type):
        if mime_type not in _SUPPORTED_MEDIA_TYPES:
            raise base.rejected_request_error()
        return {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": mime_type,
                "data": base64.standard_b64encode(image_bytes).decode("ascii"),
            },
        }

    @staticmethod
    def _document_block(pdf_bytes):
        # Claude reads both the text layer and the page images of a PDF, so
        # scanned PDFs work too.
        return {
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": base64.standard_b64encode(pdf_bytes).decode("ascii"),
            },
        }

    def _create(self, output_config, **kwargs):
        if output_config:
            kwargs["output_config"] = output_config
        return self._call(
            lambda client: client.messages.create(model=self.model, **kwargs)
        )

    def _call(self, request):
        if not self.api_key:
            # Without a key the SDK would fall back to the server's environment.
            raise base.missing_key_error()
        try:
            with self._client() as client:
                return request(client)
        except anthropic.APITimeoutError as e:
            base.log_provider_error(self.provider, e)
            raise base.timeout_error() from None
        except anthropic.APIConnectionError as e:
            base.log_provider_error(self.provider, e)
            raise base.connection_error() from None
        except anthropic.APIStatusError as e:
            base.log_provider_error(self.provider, e, e.status_code)
            raise self._map_status_error(e).with_status(e.status_code) from None
        except anthropic.AnthropicError as e:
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
        return base.rejected_request_error()

    def answer(self, system, text, schema, name):
        message = self._create(
            max_tokens=MAX_TOKENS,
            system=system,
            output_config=self._output_config(schema),
            messages=[{"role": "user", "content": [{"type": "text", "text": text}]}],
        )
        return self._text(message)

    @staticmethod
    def _text(message):
        if message.stop_reason == "refusal":
            raise base.refused_error()
        if message.stop_reason == "max_tokens":
            raise base.truncated_error()

        text = "".join(block.text for block in message.content if block.type == "text")
        if not text.strip():
            raise base.empty_output_error()
        return text

    def verify_key(self):
        self._create(
            max_tokens=VERIFY_MAX_TOKENS,
            output_config=self._output_config(),
            messages=[
                {
                    "role": "user",
                    "content": [
                        self._image_block(base.test_image(), base.TEST_IMAGE_MIME_TYPE),
                        {"type": "text", "text": base.VERIFY_PROMPT},
                    ],
                }
            ],
        )

    def list_models(self):
        # Iterating the page follows `has_more` / `after_id` automatically.
        ids = self._call(lambda client: [model.id for model in client.models.list()])
        return self.sort_models(ids)
