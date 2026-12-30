class AIError(Exception):
    """Base class for the errors of AI features, with a message for the user.

    `hint` says why it may have happened and what to do about it.
    """

    def __init__(self, message="", hint=""):
        super().__init__(message)
        self.hint = hint
        self.status = None
        self.provider = ""
        self.model = ""

    def with_status(self, status):
        """Record the HTTP status the provider answered with."""
        self.status = status
        return self


class NotConfigured(AIError):
    """No provider or credential is configured for the user."""


class InvalidCredentials(AIError):
    """The provider rejected the credentials or configuration."""


class RateLimited(AIError):
    """The provider or the application rate limit was hit."""


class ExtractionFailed(AIError):
    """The provider failed, or its answer could not be used."""
