class ReceiptError(Exception):
    """Base class for receipt scanning errors."""


class NotConfigured(ReceiptError):
    """No provider or credential is configured for the user."""


class InvalidCredentials(ReceiptError):
    """The provider rejected the credentials or configuration."""


class RateLimited(ReceiptError):
    """The provider or the application rate limit was hit."""


class ExtractionFailed(ReceiptError):
    """The receipt could not be parsed."""
