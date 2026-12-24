import datetime
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class ParsedReceipt:
    merchant: str | None = None
    date: datetime.date | None = None
    total: Decimal | None = None
    currency_code: str | None = None
    category_id: str | None = None
    description: str | None = None
    confidence: float | None = None
    merchant_tag: str | None = None
    tags: tuple[str, ...] = ()
    # Names of the fields the model answered with something unusable.
    unreadable: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReceiptContext:
    """Everything the user prompt and the schema are built from.

    Built once per request by `suggestions.build_receipt_context()`. The lists
    are empty when the matching `fill_*` flag is off, and nothing about them
    is sent to the provider then.
    """

    # (id, name, description) tuples of the categories usable for expenditures.
    categories: tuple[tuple[str, str, str], ...] = ()
    # Names of the user's most-used tags.
    tags: tuple[str, ...] = ()
    # Hints for dates, currency symbols and the language of the description.
    language: str = ""
    currency_code: str = ""
    today: datetime.date | None = field(default=None)
    # The user's free-text preferences (Settings.receipt_instructions).
    instructions: str = ""
    fill_category: bool = True
    fill_tags: bool = True


class ReceiptExtractor(ABC):
    """What reading receipts adds to an AI provider's client."""

    @abstractmethod
    def extract(self, receipt, context):
        """Return a ParsedReceipt for a receipt.

        `receipt` is a `documents.ReceiptInput`: an image, a PDF or text.
        `context` is a ReceiptContext. Providers only send the receipt, what
        `prompt.build_user_prompt(context)` and `prompt.build_schema()` give
        them, and the receipt text wrapped by `prompt.receipt_text_block()`.
        """
