from cryptography.fernet import InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import import_string
from django.utils.translation import gettext as _

from .. import constants
from ..exceptions import InvalidCredentials, NotConfigured, ReceiptError
from .base import ParsedReceipt, ReceiptExtractor
from .fake import FakeExtractor

__all__ = [
    "ParsedReceipt",
    "ReceiptExtractor",
    "FakeExtractor",
    "get_extractor",
    "get_extractor_for_credential",
    "is_available",
]

# Imported lazily: the SDKs are slow to import and only one is needed.
EXTRACTOR_CLASSES = {
    constants.CLAUDE: "contuga.contrib.receipts.extractors.claude.ClaudeExtractor",
    constants.GEMINI: "contuga.contrib.receipts.extractors.gemini.GeminiExtractor",
    constants.OPENAI_COMPATIBLE: (
        "contuga.contrib.receipts.extractors.openai_compatible."
        "OpenAICompatibleExtractor"
    ),
}


def _use_fake():
    return getattr(settings, "RECEIPT_EXTRACTOR_OVERRIDE", None) == "fake"


def get_extractor_class(provider):
    try:
        path = EXTRACTOR_CLASSES[provider]
    except KeyError:
        raise NotConfigured(_("Unknown AI provider.")) from None
    return import_string(path)


def get_extractor_for_credential(credential):
    """Return the extractor for a (possibly unsaved) AIProviderCredential."""
    extractor_class = (
        FakeExtractor if _use_fake() else get_extractor_class(credential.provider)
    )
    try:
        return extractor_class.from_credential(credential)
    except InvalidToken:
        raise InvalidCredentials(
            _("The stored API key can't be read. Please enter it again.")
        ) from None
    except ImproperlyConfigured:
        raise NotConfigured(_("AI features aren't set up on this server.")) from None


def get_extractor(user):
    """Return the extractor for the provider selected in the user's settings.

    Raises NotConfigured if no provider is selected or it has no credential.
    With ``RECEIPT_EXTRACTOR_OVERRIDE = "fake"`` it always returns a
    FakeExtractor.
    """
    if _use_fake():
        return FakeExtractor()

    from contuga.contrib.settings.models import Settings

    from ..models import AIProviderCredential

    user_settings = Settings.objects.filter(user=user).first()
    provider = user_settings.receipt_provider if user_settings else ""
    if not provider:
        raise NotConfigured(_("No AI provider is chosen in your settings."))

    credential = AIProviderCredential.objects.filter(
        user=user, provider=provider
    ).first()
    if credential is None:
        raise NotConfigured(_("Add an API key for this provider in your settings."))
    return get_extractor_for_credential(credential)


def is_available(user):
    """Whether the user has a provider set up, without asking the provider."""
    try:
        get_extractor(user)
    except ReceiptError:
        return False
    return True
