"""Reading the JSON that models answer with."""

import json
import re
from decimal import Decimal

from django.utils.translation import gettext as _

from .exceptions import ExtractionFailed

_FENCE_RE = re.compile(r"```[a-zA-Z0-9_-]*\s*\n?(.*?)```", re.DOTALL)


def invalid_answer():
    return ExtractionFailed(
        _("The model's answer could not be read."),
        hint=_(
            "The model answered, but not in the expected format. Try again, or "
            "choose another model in your settings."
        ),
    )


def _find_json_object(text):
    decoder = json.JSONDecoder(parse_float=Decimal)
    index = text.find("{")
    while index != -1:
        try:
            value, _end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            index = text.find("{", index + 1)
            continue
        if isinstance(value, dict):
            return value
        index = text.find("{", index + 1)
    raise invalid_answer()


_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "number": lambda v: isinstance(v, (int, float, Decimal))
    and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def matches(value, schema):
    """A small validator for the JSON Schema subset our prompts use."""
    if "anyOf" in schema:
        return any(matches(value, option) for option in schema["anyOf"])

    expected = schema.get("type")
    if expected is not None:
        types = expected if isinstance(expected, list) else [expected]
        if not any(_TYPES[t](value) for t in types):
            return False

    if "enum" in schema and value not in schema["enum"]:
        return False

    if isinstance(value, list) and "items" in schema:
        if not all(matches(item, schema["items"]) for item in value):
            return False

    if isinstance(value, dict):
        properties = schema.get("properties", {})
        if any(key not in value for key in schema.get("required", ())):
            return False
        if schema.get("additionalProperties") is False and any(
            key not in properties for key in value
        ):
            return False
        for key, subschema in properties.items():
            if key in value and not matches(value[key], subschema):
                return False
    return True


def validate(data, schema):
    if not matches(data, schema):
        raise invalid_answer()
    return data


def load_json_object(text):
    """The first JSON object in a model's answer, not validated.

    Handles Markdown code fences and prose around the object.
    """
    if not isinstance(text, str) or not text.strip():
        raise invalid_answer()

    candidates = [match.group(1) for match in _FENCE_RE.finditer(text)]
    candidates.append(text)

    for candidate in candidates:
        try:
            return _find_json_object(candidate)
        except ExtractionFailed:
            continue
    raise invalid_answer()


def parse_json_payload(text, schema):
    """Extract the first JSON object from a model's answer and validate it.

    Models that can't be held to the schema sometimes leave out keys or add
    their own, so missing properties are treated as null and unknown ones are
    dropped before validation; the types are then checked strictly.
    """
    data = load_json_object(text)
    properties = schema.get("properties", {})
    data = {key: data.get(key) for key in properties}
    return validate(data, schema)
