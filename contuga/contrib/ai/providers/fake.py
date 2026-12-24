import json

from . import base

INVALID_KEY = "invalid"
FAKE_MODELS = ["fake-model-b", "fake-model-a", "fake-model-b"]


class FakeProvider(base.Provider):
    """Deterministic provider for tests, e2e runs and local development.

    Selected with ``RECEIPT_EXTRACTOR_OVERRIDE = "fake"``. Makes no requests.
    """

    provider = "fake"

    def answer(self, system, text, schema, name):
        return json.dumps(example(schema))

    def verify_key(self):
        if self.api_key == INVALID_KEY:
            raise base.invalid_key_error()

    def list_models(self):
        self.verify_key()
        return self.sort_models(FAKE_MODELS)


def example(schema):
    """The first allowed value of every property, so answers are predictable."""
    if "enum" in schema:
        return next(value for value in schema["enum"] if value is not None)
    kind = schema.get("type")
    kinds = kind if isinstance(kind, list) else [kind]
    if "object" in kinds:
        return {key: example(value) for key, value in schema["properties"].items()}
    if "array" in kinds:
        return []
    if "string" in kinds:
        return "fake"
    if "integer" in kinds or "number" in kinds:
        return 1
    if "boolean" in kinds:
        return True
    return None
