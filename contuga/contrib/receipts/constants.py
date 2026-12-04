from django.utils.translation import gettext_lazy as _

CLAUDE = "claude"
GEMINI = "gemini"
OPENAI_COMPATIBLE = "openai_compatible"

NATIVE_PROVIDERS = (CLAUDE, GEMINI)

PROVIDER_CHOICES = (
    (CLAUDE, _("Claude")),
    (GEMINI, _("Gemini")),
    (OPENAI_COMPATIBLE, _("OpenAI-compatible")),
)

PROVIDERS = tuple(value for value, _label in PROVIDER_CHOICES)
