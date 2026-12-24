from contuga.contrib.ai import constants
from contuga.contrib.ai.exceptions import NotConfigured


def _verify_with_extractor(credential):
    # Imported here: the extractors import the models module.
    from .extractors import get_extractor_for_credential

    get_extractor_for_credential(credential).verify_key()


def get_verifier(provider):
    """Return a callable ``verifier(credential)`` for the provider, or None.

    The verifier makes a minimal real request through the provider's
    extractor (or the FakeExtractor when RECEIPT_EXTRACTOR_OVERRIDE="fake")
    and raises an AIError if the credential doesn't work.
    """
    if provider not in constants.PROVIDERS:
        return None
    return _verify_with_extractor


def verify_credential(credential):
    """Raise an AIError if the credential does not work."""
    verifier = get_verifier(credential.provider)
    if verifier is None:
        raise NotConfigured("Unknown provider.")
    verifier(credential)
