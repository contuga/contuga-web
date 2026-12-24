class AIError(Exception):
    """Base class for the errors of AI features, with a message for the user."""


class NotConfigured(AIError):
    """No provider or credential is configured for the user."""


class InvalidCredentials(AIError):
    """The provider rejected the credentials or configuration."""


class RateLimited(AIError):
    """The provider or the application rate limit was hit."""


class ExtractionFailed(AIError):
    """The provider failed, or its answer could not be used."""
