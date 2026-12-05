"""Validation and preparation of uploaded receipts: photos, PDFs and text files.

The kind of a file is decided by its content (magic bytes) only. The
client-supplied filename and content type are never trusted.
"""

import re
import threading
import unicodedata
from dataclasses import dataclass
from io import BytesIO

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.utils.translation import gettext_lazy as _

from .images import JPEG_QUALITY, MAX_DIMENSION, _get_size, prepare_receipt_image

KIND_IMAGE = "image"
KIND_PDF = "pdf"
KIND_TEXT = "text"
KINDS = (KIND_IMAGE, KIND_PDF, KIND_TEXT)

MIME_TYPES = {
    KIND_IMAGE: "image/jpeg",  # prepare_receipt_image always outputs JPEG.
    KIND_PDF: "application/pdf",
    KIND_TEXT: "text/plain",
}

# The stored file's extension per kind. Also used by the protected view to
# pick the content type, so it must stay in sync with
# storage.RECEIPT_EXTENSIONS.
EXTENSIONS = {KIND_IMAGE: "jpg", KIND_PDF: "pdf", KIND_TEXT: "txt"}

# The `accept` attribute of the receipt file inputs. Only a hint for the
# browser's file picker: the server decides by content.
RECEIPT_ACCEPT = "image/*,application/pdf,text/plain"

# Rendered PDF pages are never upscaled beyond this resolution.
MAX_RENDER_DPI = 300

# Text extracted from a PDF's text layer is capped at this many characters.
MAX_EXTRACTED_TEXT_CHARS = 100 * 1024

TEXT_ENCODINGS = ("utf-8-sig", "utf-8", "cp1251", "latin-1")

# Signatures of the image formats Pillow can open. The image itself is then
# verified by Pillow in prepare_receipt_image.
_IMAGE_SIGNATURES = (
    b"\xff\xd8\xff",  # JPEG
    b"\x89PNG\r\n\x1a\n",  # PNG
    b"GIF87a",
    b"GIF89a",
    b"II*\x00",  # TIFF, little-endian
    b"MM\x00*",  # TIFF, big-endian
)
_PDF_SIGNATURE = b"%PDF-"
_HEAD_SIZE = 32

# ASCII control bytes that never appear in a text receipt. Tab, line feed,
# form feed and carriage return are allowed.
_BINARY_BYTES = re.compile(rb"[\x00-\x08\x0b\x0e-\x1f\x7f]")

# Content a browser's MIME sniffer would treat as HTML or XML. A receipt never
# starts like this, and such a file is rejected rather than stored.
_MARKUP_RE = re.compile(
    r"^\s*<(?:!doctype\s+html|html|head|body|script|iframe|style|title|"
    r"svg|\?xml|!--|div|table|a|p|br|b|h1|font)[\s>/]",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ReceiptInput:
    """A prepared receipt as the extractors receive it.

    `data` holds the bytes to send: a JPEG for an image, the original bytes for
    a PDF and the normalised UTF-8 text for a text file. `text` is set for text
    files only.
    """

    kind: str
    data: bytes
    text: str | None = None
    mime_type: str = ""

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"Unknown receipt kind: {self.kind!r}")
        if not self.mime_type:
            object.__setattr__(self, "mime_type", MIME_TYPES[self.kind])

    def __repr__(self):
        # Never include the receipt's content.
        return f"<ReceiptInput kind={self.kind!r} size={len(self.data)}>"


def _read(file, size=-1):
    file.seek(0)
    data = file.read(size)
    file.seek(0)
    return data


def _is_image_signature(head):
    if head.startswith(_IMAGE_SIGNATURES):
        return True
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return True
    # BMP: "BM", the file size, then four reserved bytes that are zero.
    if head[:2] == b"BM" and head[6:10] == b"\x00\x00\x00\x00":
        return True
    # AVIF: an ISO base media file whose brand is avif or avis.
    if head[4:8] == b"ftyp" and head[8:12] in (b"avif", b"avis"):
        return True
    return False


def _looks_like_text(data):
    return bool(data) and not _BINARY_BYTES.search(data)


def detect_kind(file):
    """Return "image", "pdf" or "text" for an uploaded file, or None.

    Only the content is inspected. For text, at most the text size limit plus
    one byte is read.
    """
    head = _read(file, _HEAD_SIZE)
    if _is_image_signature(head):
        return KIND_IMAGE
    if head.startswith(_PDF_SIGNATURE):
        return KIND_PDF
    sample = _read(file, _max_text_bytes() + 1)
    if _looks_like_text(sample):
        return KIND_TEXT
    return None


def _max_text_bytes():
    return settings.RECEIPT_MAX_TEXT_KB * 1024


def _invalid_file():
    return ValidationError(
        _("Upload a valid receipt. The file is corrupted or can't be read."),
        code="invalid_file",
    )


def _unsupported_type():
    if set(KINDS) <= set(settings.RECEIPT_ALLOWED_TYPES):
        message = _(
            "This file type isn't supported. Upload a photo, a PDF or a text file."
        )
    else:
        message = _("This file type isn't supported.")
    return ValidationError(message, code="unsupported_type")


def _check_upload_size(file):
    max_mb = settings.RECEIPT_MAX_UPLOAD_MB
    if _get_size(file) > max_mb * 1024 * 1024:
        raise ValidationError(
            _("The file is too large. The maximum size is %(max_mb)s MB."),
            code="too_large",
            params={"max_mb": max_mb},
        )


def prepare_receipt(file):
    """Validate an uploaded receipt.

    Returns ``(ReceiptInput, ContentFile)``: what the extractors receive and
    what is stored. The ContentFile's name only carries the extension; the
    storage path is chosen by `storage.receipt_upload_to`. Raises a
    ValidationError with a code: invalid_file, too_large, too_many_pages,
    encrypted_pdf or unsupported_type (images can also raise the codes of
    `prepare_receipt_image`).
    """
    _check_upload_size(file)

    kind = detect_kind(file)
    if kind is None or kind not in settings.RECEIPT_ALLOWED_TYPES:
        raise _unsupported_type()

    if kind == KIND_IMAGE:
        content = prepare_receipt_image(file)
        data = content.read()
        content.seek(0)
        return ReceiptInput(kind=KIND_IMAGE, data=data), content
    if kind == KIND_PDF:
        return _prepare_pdf(file)
    return _prepare_text(file)


# --- PDF ---------------------------------------------------------------------


def _open_pdf(data):
    from pypdf import PdfReader

    return PdfReader(BytesIO(data), strict=False)


def _prepare_pdf(file):
    data = _read(file)
    try:
        reader = _open_pdf(data)
        encrypted = reader.is_encrypted
        page_count = None if encrypted else len(reader.pages)
    except Exception:  # pypdf raises many exception types on broken files.
        raise _invalid_file() from None

    if encrypted:
        raise ValidationError(
            _(
                "The PDF is password-protected or encrypted. Upload an "
                "unprotected copy, a photo or a screenshot of the receipt."
            ),
            code="encrypted_pdf",
        )
    if not page_count:
        raise _invalid_file()

    max_pages = settings.RECEIPT_MAX_PDF_PAGES
    if page_count > max_pages:
        raise ValidationError(
            _("The PDF has too many pages. The maximum is %(max_pages)s."),
            code="too_many_pages",
            params={"max_pages": max_pages},
        )

    # The original bytes are stored and sent: nothing is rendered or rewritten
    # on the server.
    receipt = ReceiptInput(kind=KIND_PDF, data=data)
    return receipt, ContentFile(data, name=f"receipt.{EXTENSIONS[KIND_PDF]}")


def extract_pdf_text(data):
    """Return the text layer of a PDF, normalised and capped in length.

    Returns an empty string for a PDF without a text layer (a scan) or one that
    can't be read.
    """
    parts = []
    length = 0
    try:
        reader = _open_pdf(data)
        if reader.is_encrypted:
            return ""
        for page in reader.pages[: settings.RECEIPT_MAX_PDF_PAGES]:
            page_text = page.extract_text() or ""
            parts.append(page_text)
            length += len(page_text)
            if length >= MAX_EXTRACTED_TEXT_CHARS:
                break
    except Exception:  # A broken page means no usable text.
        return ""
    text = normalize_text("\n".join(parts))
    return text[:MAX_EXTRACTED_TEXT_CHARS]


# pdfium isn't thread-safe, and the development server is threaded.
_pdfium_lock = threading.Lock()


def render_pdf_pages(data):
    """Render a PDF's pages as JPEG images for providers that can't read PDFs.

    Each page is scaled to fit MAX_DIMENSION, like a photo. Returns an empty
    list for a PDF that can't be rendered.
    """
    import pypdfium2 as pdfium

    images = []
    with _pdfium_lock:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError:
            return []
        try:
            for index in range(min(len(pdf), settings.RECEIPT_MAX_PDF_PAGES)):
                page = pdf[index]
                longest_side = max(page.get_size()) or 1
                scale = min(MAX_DIMENSION / longest_side, MAX_RENDER_DPI / 72)
                image = page.render(scale=scale).to_pil().convert("RGB")
                output = BytesIO()
                image.save(output, format="JPEG", quality=JPEG_QUALITY, optimize=True)
                images.append(output.getvalue())
        except pdfium.PdfiumError:
            return []
        finally:
            pdf.close()
    return images


# --- Text --------------------------------------------------------------------


def decode_text(data):
    for encoding in TEXT_ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise _invalid_file()  # Unreachable: latin-1 decodes any bytes.


_ALLOWED_CONTROLS = {"\n", "\t"}


def normalize_text(text):
    """Use \\n line endings and drop control characters except \\n and \\t."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(
        char
        for char in text
        if char in _ALLOWED_CONTROLS or unicodedata.category(char) != "Cc"
    ).strip()


def _prepare_text(file):
    max_bytes = _max_text_bytes()
    too_large = ValidationError(
        _("The text file is too large. The maximum size is %(max_kb)s KB."),
        code="too_large",
        params={"max_kb": settings.RECEIPT_MAX_TEXT_KB},
    )
    # The size reported by the upload is checked first, then what was read.
    if _get_size(file) > max_bytes:
        raise too_large
    data = _read(file, max_bytes + 1)
    if len(data) > max_bytes:
        raise too_large
    if not _looks_like_text(data):
        raise _unsupported_type()

    text = normalize_text(decode_text(data))
    if not text:
        raise _invalid_file()
    if _MARKUP_RE.match(text):
        raise _unsupported_type()

    encoded = text.encode("utf-8")
    receipt = ReceiptInput(kind=KIND_TEXT, data=encoded, text=text)
    return receipt, ContentFile(encoded, name=f"receipt.{EXTENSIONS[KIND_TEXT]}")
