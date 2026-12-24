from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext as _

from contuga.contrib.ai import constants
from contuga.contrib.ai.exceptions import AIError
from contuga.contrib.ai.url_safety import validate_base_url

from . import models
from .verification import verify_credential


def _verify(credential):
    if credential.provider == constants.OPENAI_COMPATIBLE:
        try:
            validate_base_url(credential.base_url)
        except ValidationError as e:
            raise ValidationError({"base_url": e.messages})
    try:
        verify_credential(credential)
    except AIError as e:
        # Any failure, including a rate limit or timeout, means the key
        # couldn't be confirmed, so it isn't saved.
        raise ValidationError(str(e) or _("The credential could not be verified."))
    credential.last_verified_at = timezone.now()


def prepare_credential(user, provider, api_key, model, base_url, instance=None):
    """Build and verify a user's credential for a provider without saving it.

    A blank `api_key` keeps the existing key, unless the base URL changes. Raises ValidationError if
    validation or key verification fails.
    """
    if provider not in constants.PROVIDERS:
        raise ValidationError({"provider": _("Unknown provider.")})

    if instance is None:
        instance = models.AIProviderCredential.objects.filter(
            user=user, provider=provider
        ).first() or models.AIProviderCredential(user=user, provider=provider)

    if (
        instance.encrypted_api_key
        and not api_key
        and (base_url or "").rstrip("/") != instance.base_url.rstrip("/")
    ):
        # The saved key belongs to the old address and must not be sent to
        # another one.
        raise ValidationError(
            {
                "api_key": _(
                    "Enter the API key for the new base URL. If it needs none, "
                    "remove this provider and add it again."
                )
            }
        )

    instance.model = model or ""
    instance.base_url = base_url or ""
    if api_key:
        instance.set_api_key(api_key)

    instance.full_clean(validate_constraints=False)
    _verify(instance)
    return instance


def save_credential(user, provider, api_key, model, base_url, instance=None):
    """Create or replace a user's credential. Saves nothing if it's invalid."""
    instance = prepare_credential(
        user, provider, api_key, model, base_url, instance=instance
    )
    instance.save()
    return instance


def reverify_credential(credential):
    """Re-run verification on a saved credential and record the time."""
    _verify(credential)
    credential.save(update_fields=["last_verified_at", "updated_at"])
    return credential
