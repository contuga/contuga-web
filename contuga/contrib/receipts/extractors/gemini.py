from google.genai import types

from contuga.contrib.ai.providers import base
from contuga.contrib.ai.providers.gemini import MAX_OUTPUT_TOKENS, GeminiProvider

from .. import documents
from . import prompt
from .base import ReceiptExtractor


class GeminiExtractor(ReceiptExtractor, GeminiProvider):
    def _receipt_part(self, receipt):
        """The receipt's own part, separate from the instructions."""
        if receipt.kind == documents.KIND_IMAGE:
            return self._image_part(receipt.data, receipt.mime_type)
        if receipt.kind == documents.KIND_PDF:
            # Inline PDF data: Gemini reads the text and the page images.
            return types.Part.from_bytes(data=receipt.data, mime_type="application/pdf")
        if receipt.kind == documents.KIND_TEXT:
            return types.Part.from_text(text=prompt.receipt_text_block(receipt.text))
        raise base.unsupported_document_error()

    def extract(self, receipt, context):
        receipt_part = self._receipt_part(receipt)
        response = self._generate(
            contents=[
                types.Content(
                    role="user",
                    parts=[
                        receipt_part,
                        types.Part.from_text(text=prompt.build_user_prompt(context)),
                    ],
                )
            ],
            config=types.GenerateContentConfig(
                system_instruction=prompt.SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_json_schema=prompt.schema_for(context),
                max_output_tokens=MAX_OUTPUT_TOKENS,
                thinking_config=self._thinking_config(),
            ),
        )
        return prompt.parse_receipt_text(self._response_text(response), context)
