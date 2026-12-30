import functools
import io
import logging
from abc import ABC, abstractmethod

from django.utils.translation import gettext as _

from ..exceptions import (
    ExtractionFailed,
    InvalidCredentials,
    NotConfigured,
    RateLimited,
)

logger = logging.getLogger("contuga.ai")

# Client settings shared by the real providers. nginx gives up on a request
# after 60s, and a retry of a timed out attempt wouldn't fit in that.
REQUEST_TIMEOUT = 30
MAX_RETRIES = 0


class Provider(ABC):
    """A client for the API of an AI provider.

    Subclasses map their SDK's exceptions onto ours and must never put the API
    key, what was sent or the provider's response body into an
    exception message or a log record.
    """

    provider = None

    def __init__(self, api_key="", model="", base_url="", transport=None):
        self.api_key = api_key or ""
        self.model = model or self.default_model()
        self.base_url = base_url or ""
        # An httpx2 transport, only used by tests to avoid the network.
        self.transport = transport
        self.timeout = REQUEST_TIMEOUT
        self.max_retries = MAX_RETRIES

    @classmethod
    def from_credential(cls, credential, **kwargs):
        return cls(
            api_key=credential.api_key,
            model=credential.model,
            base_url=credential.base_url,
            **kwargs,
        )

    def default_model(self):
        return ""

    def __repr__(self):
        # Never include the key.
        return f"<{type(self).__name__} model={self.model!r}>"

    @abstractmethod
    def answer(self, system, text, schema, name):
        """Return the model's answer to a text-only prompt, as text meant to
        be JSON matching `schema`, which is called `name` where a provider
        needs a name. Raise an AIError if it fails."""

    @abstractmethod
    def verify_key(self):
        """Make a minimal real request. Raise an AIError if it fails."""

    @abstractmethod
    def list_models(self):
        """Return the model IDs the provider offers, default model first.

        Raise an AIError if the request fails. Use `sort_models()`.
        """

    def sort_models(self, model_ids):
        return sort_models(self.provider, model_ids)


def sort_models(provider, model_ids):
    """Dedupe, then put the provider's default model first, the rest A-Z."""
    from django.conf import settings

    unique = sorted({model_id for model_id in model_ids if model_id})
    default = settings.RECEIPT_DEFAULT_MODELS.get(provider, "")
    if default in unique:
        unique.remove(default)
        unique.insert(0, default)
    return unique


def log_provider_error(provider, error, status=None):
    # Only the exception class and status code: SDK messages can contain the
    # response body, and some providers echo part of the key back.
    logger.warning(
        "AI provider request failed: provider=%s status=%s error=%s",
        provider,
        status,
        type(error).__name__,
    )


def missing_key_error():
    return NotConfigured(_("Add an API key for this provider in your settings."))


def invalid_key_error():
    return InvalidCredentials(
        _("The API key was rejected by the provider."),
        hint=_(
            "The key may be wrong, expired or without access to this model. Enter it "
            "again in your settings."
        ),
    )


def model_not_found_error():
    return InvalidCredentials(
        _("The model was not found. Check the model name in your settings."),
        hint=_(
            "The provider may have retired the model, or your key may have no access "
            "to it. If you entered a base URL, check it too."
        ),
    )


def no_images_error():
    return InvalidCredentials(
        _("This model doesn't accept images."),
        hint=_("Choose a model that can read images in your settings."),
    )


def rate_limited_error():
    return RateLimited(
        _("The provider's rate limit or quota was reached. Try again later."),
        hint=_(
            "Free plans allow only a few requests per minute or day. Check your usage "
            "and billing in your account with the provider."
        ),
    )


def timeout_error():
    return ExtractionFailed(
        _("The provider took too long to respond."),
        hint=_(
            "There was no answer within %(seconds)s seconds. The provider may be "
            "busy, or the model slow. Try again, or choose a faster model."
        )
        % {"seconds": REQUEST_TIMEOUT},
    )


def connection_error():
    return ExtractionFailed(
        _("The provider could not be reached."),
        hint=_(
            "The provider may be down, or this server may have no connection to it. "
            "If you entered a base URL, check it too."
        ),
    )


def provider_error():
    return ExtractionFailed(
        _("The provider returned an error. Try again later."),
        hint=_("The problem is on the provider's side and usually passes by itself."),
    )


def unsupported_document_error():
    return ExtractionFailed(_("This provider can't read this kind of file."))


def rejected_request_error():
    return ExtractionFailed(
        _("The provider rejected the request."),
        hint=_(
            "The model may not support this kind of file or request. Choose another "
            "model in your settings."
        ),
    )


def refused_error():
    return ExtractionFailed(
        _("The model declined to answer."),
        hint=_(
            "The provider's safety filters may have blocked the content. Try another "
            "file, such as a photo that shows only the receipt, or another model."
        ),
    )


def truncated_error():
    return ExtractionFailed(
        _("The model's answer was cut off."),
        hint=_(
            "The answer was longer than allowed. Try again, or choose another model in "
            "your settings."
        ),
    )


def too_long_error():
    return ExtractionFailed(
        _("This is too long for the model to read."),
        hint=_(
            "Try a shorter file, or choose a model that can read longer ones in your "
            "settings."
        ),
    )


def empty_output_error():
    return ExtractionFailed(
        _("The model returned no answer."),
        hint=_("Try again, or choose another model in your settings."),
    )


IMAGE_ERROR_HINTS = ("image", "vision", "multimodal", "modality", "modalities")


def looks_like_image_error(message):
    message = (message or "").lower()
    return any(hint in message for hint in IMAGE_ERROR_HINTS)


LENGTH_ERROR_HINTS = (
    "context length",
    "context_length",
    "context window",
    "maximum context",
    "too many tokens",
    "prompt is too long",
)


def looks_like_length_error(message):
    message = (message or "").lower()
    return any(hint in message for hint in LENGTH_ERROR_HINTS)


VERIFY_PROMPT = "Reply with one word: OK"


@functools.cache
def test_image():
    """A tiny PNG used by verify_key() to check that the model accepts images."""
    from PIL import Image

    image = Image.new("RGB", (16, 16), "white")
    for x in range(4, 12):
        image.putpixel((x, 8), (0, 0, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


TEST_IMAGE_MIME_TYPE = "image/png"
