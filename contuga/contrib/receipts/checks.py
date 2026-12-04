from django.conf import settings
from django.core.checks import Warning, register


@register()
def check_encryption_keys(app_configs, **kwargs):
    if getattr(settings, "FIELD_ENCRYPTION_KEYS", None):
        return []
    return [
        Warning(
            "FIELD_ENCRYPTION_KEYS is not set.",
            hint=(
                "AI provider API keys cannot be stored without it. Set the "
                "FIELD_ENCRYPTION_KEYS environment variable to a Fernet key."
            ),
            id="receipts.W001",
        )
    ]
