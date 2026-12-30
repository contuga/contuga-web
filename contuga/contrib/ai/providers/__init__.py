from cryptography.fernet import InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import import_string
from django.utils.translation import gettext as _

from .. import constants
from ..exceptions import AIError, InvalidCredentials, NotConfigured

FAKE = "fake"

# Imported lazily: the SDKs are slow to import and only one is needed.
PROVIDER_CLASSES = {
    constants.CLAUDE: "contuga.contrib.ai.providers.claude.ClaudeProvider",
    constants.GEMINI: "contuga.contrib.ai.providers.gemini.GeminiProvider",
    constants.OPENAI_COMPATIBLE: (
        "contuga.contrib.ai.providers.openai_compatible.OpenAICompatibleProvider"
    ),
    FAKE: "contuga.contrib.ai.providers.fake.FakeProvider",
}


def _use_fake():
    return getattr(settings, "RECEIPT_EXTRACTOR_OVERRIDE", None) == FAKE


def get_provider_for_credential(credential, classes=PROVIDER_CLASSES):
    """The client for a (possibly unsaved) AIProviderCredential. `classes`
    lets a feature use its own subclasses of the clients."""
    if not _use_fake() and credential.provider not in constants.PROVIDERS:
        raise NotConfigured(_("Unknown AI provider."))
    provider_class = import_string(
        classes[FAKE if _use_fake() else credential.provider]
    )
    try:
        return provider_class.from_credential(credential)
    except InvalidToken:
        raise InvalidCredentials(
            _("The stored API key can't be read. Please enter it again."),
            hint=_("The server's encryption key has probably changed."),
        ) from None
    except ImproperlyConfigured:
        raise NotConfigured(
            _("AI features aren't set up on this server."),
            hint=_("The administrator has to set FIELD_ENCRYPTION_KEYS correctly."),
        ) from None


def get_provider(user, classes=PROVIDER_CLASSES):
    """The client for the provider selected in the user's settings.

    Raises NotConfigured if no provider is selected or it has no credential.
    With ``RECEIPT_EXTRACTOR_OVERRIDE = "fake"`` it's always the fake one.
    """
    if _use_fake():
        return import_string(classes[FAKE])()

    from contuga.contrib.receipts.models import AIProviderCredential
    from contuga.contrib.settings.models import Settings

    user_settings = Settings.objects.filter(user=user).first()
    provider = user_settings.receipt_provider if user_settings else ""
    if not provider:
        raise NotConfigured(_("No AI provider is chosen in your settings."))

    credential = AIProviderCredential.objects.filter(
        user=user, provider=provider
    ).first()
    if credential is None:
        raise NotConfigured(_("Add an API key for this provider in your settings."))
    return get_provider_for_credential(credential, classes)


def is_available(user):
    """Whether the user has a provider set up, without asking the provider."""
    try:
        get_provider(user)
    except AIError:
        return False
    return True
