from django.utils.translation import gettext as _

from contuga.contrib.ai.exceptions import ExtractionFailed
from contuga.contrib.ai.providers import base
from contuga.contrib.ai.providers.openai_compatible import OpenAICompatibleProvider

from .. import documents
from . import prompt
from .base import ReceiptExtractor


class OpenAICompatibleExtractor(ReceiptExtractor, OpenAICompatibleProvider):
    @staticmethod
    def _text_part(text):
        return {"type": "text", "text": prompt.receipt_text_block(text)}

    def _receipt_parts(self, receipt):
        """The receipt's own content parts, separate from the instructions.

        Support for PDF input varies between servers, so a PDF is sent as its
        text layer, or as page images when it has none (a scan).
        """
        if receipt.kind == documents.KIND_IMAGE:
            return [self._image_part(receipt.data, receipt.mime_type)]
        if receipt.kind == documents.KIND_PDF:
            text = documents.extract_pdf_text(receipt.data)
            if text.strip():
                return [self._text_part(text)]
            pages = documents.render_pdf_pages(receipt.data)
            if not pages:
                raise ExtractionFailed(
                    _(
                        "This PDF can't be read. Upload a photo or a screenshot "
                        "of the receipt instead."
                    )
                )
            return [self._image_part(page, "image/jpeg") for page in pages]
        if receipt.kind == documents.KIND_TEXT:
            return [self._text_part(receipt.text)]
        raise base.unsupported_document_error()

    def extract(self, receipt, context):
        receipt_parts = self._receipt_parts(receipt)
        completion = self._create_with_fallback(
            prompt.schema_for(context),
            prompt.SCHEMA_NAME,
            messages=[
                {"role": "system", "content": prompt.SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt.build_user_prompt(context)},
                        *receipt_parts,
                    ],
                },
            ],
        )

        return prompt.parse_receipt_text(self._content(completion), context)
