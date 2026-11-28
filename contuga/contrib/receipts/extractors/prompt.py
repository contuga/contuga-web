"""The prompt, JSON schema and output parsing shared by every extractor."""

import datetime
import json
import re
from decimal import Decimal, InvalidOperation

from django.utils.translation import gettext as _

from ..exceptions import ExtractionFailed
from .base import ParsedReceipt

MAX_DESCRIPTION_LENGTH = 120
MAX_MERCHANT_LENGTH = 200

SYSTEM_PROMPT = f"""\
You read photos of shop receipts for a personal expense tracker and return the \
data as a single JSON object.

The receipts are often Bulgarian, printed in Cyrillic. Bulgaria adopted the \
euro in 2026, so during the transition a receipt may show amounts in both BGN \
(лв.) and EUR (€). Return the currency of the amount that was actually paid.

Return these fields:
- "merchant": the shop or company name, as printed.
- "date": the purchase date in ISO format YYYY-MM-DD. Receipts usually print \
dates as DD.MM.YYYY, so 05.03.2026 is 2026-03-05.
- "total": the final total paid, as a number with a dot as the decimal \
separator: after discounts and including VAT.
- "currency_code": the ISO 4217 code of the paid amount, for example "BGN" or \
"EUR".
- "category_id": the id of the best matching category from the list in the \
user's message. Use only an id from that list. Use null if none fits.
- "description": a short summary of the purchase, such as the merchant and the \
main items, at most {MAX_DESCRIPTION_LENGTH} characters.
- "confidence": how sure you are of the total and date, from 0 to 1.

Use null for any field you can't read or aren't sure about. Don't guess. \
Reply with the JSON object only."""


def _nullable(schema):
    return {"anyOf": [schema, {"type": "null"}]}


# JSON Schema subset understood by Claude structured outputs, OpenAI
# `json_schema` (strict) and Gemini `response_json_schema`: no length or
# numeric constraints, every property required, no additional properties.
RECEIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "merchant": _nullable({"type": "string"}),
        "date": _nullable(
            {"type": "string", "description": "Purchase date as YYYY-MM-DD."}
        ),
        "total": _nullable(
            {"type": "number", "description": "Final total paid, incl. VAT."}
        ),
        "currency_code": _nullable(
            {"type": "string", "description": "ISO 4217 code, e.g. BGN or EUR."}
        ),
        "category_id": _nullable({"type": "string"}),
        "description": _nullable({"type": "string"}),
        "confidence": _nullable({"type": "number"}),
    },
    "required": [
        "merchant",
        "date",
        "total",
        "currency_code",
        "category_id",
        "description",
        "confidence",
    ],
    "additionalProperties": False,
}

SCHEMA_NAME = "receipt"


def build_user_prompt(categories):
    """The text sent next to the image. `categories` is [(id, name), ...]."""
    listing = json.dumps(
        [{"id": str(pk), "name": name} for pk, name in categories],
        ensure_ascii=False,
    )
    return (
        "Read this receipt and return the JSON object.\n"
        f"Categories to choose category_id from: {listing}"
    )


# --- Parsing ---------------------------------------------------------------

_FENCE_RE = re.compile(r"```[a-zA-Z0-9_-]*\s*\n?(.*?)```", re.DOTALL)


def _invalid():
    return ExtractionFailed(_("The model's answer could not be read."))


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
    raise _invalid()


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


def _matches(value, schema):
    """A small validator for the JSON Schema subset used in RECEIPT_SCHEMA."""
    if "anyOf" in schema:
        return any(_matches(value, option) for option in schema["anyOf"])

    expected = schema.get("type")
    if expected is not None:
        types = expected if isinstance(expected, list) else [expected]
        if not any(_TYPES[t](value) for t in types):
            return False

    if "enum" in schema and value not in schema["enum"]:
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
            if key in value and not _matches(value[key], subschema):
                return False
    return True


def validate(data, schema=RECEIPT_SCHEMA):
    if not _matches(data, schema):
        raise _invalid()
    return data


def parse_json_payload(text, schema=RECEIPT_SCHEMA):
    """Extract the first JSON object from a model's answer and validate it.

    Handles Markdown code fences and prose around the object. Models that
    can't be held to the schema sometimes leave out keys or add their own, so
    missing properties are treated as null and unknown ones are dropped
    before validation; the types are then checked strictly.
    """
    if not isinstance(text, str) or not text.strip():
        raise _invalid()

    candidates = [match.group(1) for match in _FENCE_RE.finditer(text)]
    candidates.append(text)

    data = None
    for candidate in candidates:
        try:
            data = _find_json_object(candidate)
            break
        except ExtractionFailed:
            continue
    if data is None:
        raise _invalid()

    properties = schema.get("properties", {})
    data = {key: data.get(key) for key in properties}
    return validate(data, schema)


_CURRENCY_RE = re.compile(r"^[A-Za-z]{3}$")


def _clean_text(value, max_length):
    if value is None:
        return None
    value = " ".join(value.split())
    return value[:max_length] or None


def _parse_total(value):
    if value is None:
        return None
    try:
        total = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise _invalid()
    if not total.is_finite():
        raise _invalid()
    return total


def _parse_date(value):
    if value is None:
        return None
    value = value.strip()
    # Only the plain YYYY-MM-DD form; fromisoformat() also accepts others.
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise _invalid()
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise _invalid()


def _parse_currency(value):
    if value is None:
        return None
    value = value.strip()
    if not _CURRENCY_RE.match(value):
        raise _invalid()
    return value.upper()


def _parse_confidence(value):
    if value is None:
        return None
    confidence = float(value)
    if not 0 <= confidence <= 1:
        return None
    return confidence


def to_parsed_receipt(data):
    """Turn a validated payload into a ParsedReceipt, parsing strictly."""
    category_id = data.get("category_id")
    if category_id is not None:
        category_id = category_id.strip() or None

    return ParsedReceipt(
        merchant=_clean_text(data.get("merchant"), MAX_MERCHANT_LENGTH),
        date=_parse_date(data.get("date")),
        total=_parse_total(data.get("total")),
        currency_code=_parse_currency(data.get("currency_code")),
        category_id=category_id,
        description=_clean_text(data.get("description"), MAX_DESCRIPTION_LENGTH),
        confidence=_parse_confidence(data.get("confidence")),
    )


def parse_receipt_text(text):
    return to_parsed_receipt(parse_json_payload(text))
