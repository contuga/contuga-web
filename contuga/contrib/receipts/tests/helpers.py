import shutil
import tempfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image
from pypdf import PdfReader, PdfWriter


class PrivateMediaMixin:
    """Redirect PRIVATE_MEDIA_ROOT to a temporary directory for each test."""

    def setUp(self):
        super().setUp()
        self.private_root = tempfile.mkdtemp(prefix="private_media_")
        self.addCleanup(shutil.rmtree, self.private_root, ignore_errors=True)
        override = override_settings(PRIVATE_MEDIA_ROOT=self.private_root)
        override.enable()
        self.addCleanup(override.disable)


def make_image_bytes(size=(40, 30), mode="RGB", format="JPEG", exif=None, color=None):
    image = Image.new(mode, size, color or (200, 10, 10))
    output = BytesIO()
    kwargs = {"exif": exif} if exif is not None else {}
    image.save(output, format=format, **kwargs)
    return output.getvalue()


def make_upload(name="photo.jpg", content_type="image/jpeg", **kwargs):
    return SimpleUploadedFile(name, make_image_bytes(**kwargs), content_type)


def _pdf_string(text):
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return f"({escaped})"


def make_pdf_bytes(lines=("Fake Market", "TOTAL 12.34"), pages=1):
    """A minimal PDF built by hand: each page shows `lines` in Helvetica.

    With no lines the pages are blank, like a scan without a text layer.
    """
    page_ids = [4 + 2 * index for index in range(pages)]
    objects = {
        1: "<< /Type /Catalog /Pages 2 0 R >>",
        2: "<< /Type /Pages /Kids [{}] /Count {} >>".format(
            " ".join(f"{pk} 0 R" for pk in page_ids), pages
        ),
        3: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    operators = ["BT", "/F1 12 Tf", "14 TL", "20 360 Td"]
    operators += [f"{_pdf_string(line)} Tj T*" for line in lines]
    operators.append("ET")
    content = "\n".join(operators)
    for page_id in page_ids:
        objects[page_id] = (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {page_id + 1} 0 R >>"
        )
        objects[page_id + 1] = (
            f"<< /Length {len(content.encode('latin-1'))} >>\n"
            f"stream\n{content}\nendstream"
        )

    output = BytesIO()
    output.write(b"%PDF-1.4\n")
    offsets = {}
    for number in sorted(objects):
        offsets[number] = output.tell()
        output.write(f"{number} 0 obj\n{objects[number]}\nendobj\n".encode("latin-1"))
    xref = output.tell()
    size = max(objects) + 1
    output.write(f"xref\n0 {size}\n0000000000 65535 f \n".encode())
    for number in range(1, size):
        output.write(f"{offsets[number]:010d} 00000 n \n".encode())
    output.write(
        f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return output.getvalue()


def make_encrypted_pdf_bytes(password="secret", **kwargs):
    """A PDF encrypted with pypdf's writer and a password."""
    writer = PdfWriter(clone_from=PdfReader(BytesIO(make_pdf_bytes(**kwargs))))
    writer.encrypt(user_password=password, owner_password=password)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def make_pdf_upload(name="receipt.pdf", content_type="application/pdf", **kwargs):
    return SimpleUploadedFile(name, make_pdf_bytes(**kwargs), content_type)


RECEIPT_TEXT = "Fake Market\nХляб 1.20\nTOTAL 12.34 BGN\n"


def make_text_upload(
    text=RECEIPT_TEXT, encoding="utf-8", name="receipt.txt", content_type="text/plain"
):
    return SimpleUploadedFile(name, text.encode(encoding), content_type)
