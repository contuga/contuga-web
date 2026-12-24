"""Shared logic for the receipt parse endpoints (site JSON view and DRF API).

Stateless: nothing is stored, and neither the receipt nor any key is logged.
"""

import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils.translation import gettext as _

from contuga.contrib.ai import exceptions
from contuga.contrib.ai.rate_limit import hit_rate_limit

from .documents import prepare_receipt
from .extractors import get_extractor
from .suggestions import build_form_suggestion, build_receipt_context

logger = logging.getLogger("contuga.receipts")

STATUS_BY_ERROR = (
    (exceptions.NotConfigured, 400, "not_configured"),
    (exceptions.InvalidCredentials, 401, "invalid_credentials"),
    (exceptions.RateLimited, 429, "rate_limited"),
    (exceptions.ExtractionFailed, 502, "extraction_failed"),
)


def parse_receipt(user, uploaded_file):
    """Return ``{"fields": {...}, "warnings": [...]}`` for an uploaded receipt.

    Raises ValidationError (bad upload) or an AIError subclass. Every call
    counts towards the user's rate limit.
    """
    if not hit_rate_limit("parse-rate", user, settings.RECEIPT_RATE_LIMIT):
        raise exceptions.RateLimited(_("Too many requests. Try again later."))

    if uploaded_file is None:
        raise ValidationError(_("No receipt file was uploaded."), code="missing_file")

    receipt, _content = prepare_receipt(uploaded_file)
    extractor = get_extractor(user)
    parsed = extractor.extract(receipt, build_receipt_context(user))
    return build_form_suggestion(user, parsed)


def error_payload(error):
    """Map an exception to ``(status, body)``; the message is safe to show."""
    if isinstance(error, ValidationError):
        code = "missing_file" if error.code == "missing_file" else "invalid_file"
        return 400, {"error": code, "message": " ".join(error.messages)}

    for error_class, status, code in STATUS_BY_ERROR:
        if isinstance(error, error_class):
            body = {"error": code, "message": str(error)}
            if code == "not_configured":
                body["settings_url"] = reverse("settings:detail")
            return status, body

    # Log only the type: messages and tracebacks might echo request data.
    logger.error("Unexpected receipt parsing error: %s", type(error).__name__)
    return 502, {
        "error": "extraction_failed",
        "message": _("The receipt could not be read. Please try again."),
    }
