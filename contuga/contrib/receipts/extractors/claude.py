from contuga.contrib.ai.providers import base
from contuga.contrib.ai.providers.claude import MAX_TOKENS, ClaudeProvider

from .. import documents
from . import prompt
from .base import ReceiptExtractor


class ClaudeExtractor(ReceiptExtractor, ClaudeProvider):
    @classmethod
    def _receipt_block(cls, receipt):
        """The receipt's own content block, separate from the instructions."""
        if receipt.kind == documents.KIND_IMAGE:
            return cls._image_block(receipt.data, receipt.mime_type)
        if receipt.kind == documents.KIND_PDF:
            return cls._document_block(receipt.data)
        if receipt.kind == documents.KIND_TEXT:
            return {"type": "text", "text": prompt.receipt_text_block(receipt.text)}
        raise base.unsupported_document_error()

    def extract(self, receipt, context):
        # Built before any request, so an unsupported receipt fails early.
        receipt_block = self._receipt_block(receipt)
        message = self._create(
            max_tokens=MAX_TOKENS,
            system=prompt.SYSTEM_PROMPT,
            output_config=self._output_config(prompt.schema_for(context)),
            messages=[
                {
                    "role": "user",
                    "content": [
                        receipt_block,
                        {"type": "text", "text": prompt.build_user_prompt(context)},
                    ],
                }
            ],
        )

        return prompt.parse_receipt_text(self._text(message), context)
