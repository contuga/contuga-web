from django.conf import settings

from .exceptions import InvalidCredentials

_VERIFIERS = {}


def get_verifier(provider):
    """Return a callable ``verifier(credential)`` for the provider, or None.

    Phase 2 registers the real extractor-backed verifiers here.
    """
    return _VERIFIERS.get(provider)


def verify_credential(credential):
    """Raise InvalidCredentials if the credential does not work."""
    verifier = get_verifier(credential.provider)
    if verifier is not None:
        verifier(credential)
        return

    if getattr(settings, "RECEIPT_EXTRACTOR_OVERRIDE", None) == "fake":
        if credential.api_key == "invalid":
            raise InvalidCredentials("The API key was rejected.")
        return

    # TODO(Phase 2): no verifier is registered yet, so accept the credential.
    return
