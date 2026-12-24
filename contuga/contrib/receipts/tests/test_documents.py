from io import BytesIO
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from PIL import Image

from .. import documents
from ..documents import (
    ReceiptInput,
    detect_kind,
    extract_pdf_text,
    prepare_receipt,
    render_pdf_pages,
)
from .helpers import (
    RECEIPT_TEXT,
    make_encrypted_pdf_bytes,
    make_image_bytes,
    make_pdf_bytes,
)


def upload(data, name="receipt.bin", content_type="application/octet-stream"):
    return SimpleUploadedFile(name, data, content_type)


class DetectKindTests(SimpleTestCase):
    def test_image_signatures(self):
        for format in ("JPEG", "PNG", "GIF", "WEBP", "BMP", "TIFF"):
            with self.subTest(format=format):
                data = make_image_bytes(format=format)
                self.assertEqual(detect_kind(upload(data)), "image")

    def test_avif_brands(self):
        for brand in (b"avif", b"avis"):
            with self.subTest(brand=brand):
                data = b"\x00\x00\x00\x1cftyp" + brand + b"\x00" * 16
                self.assertEqual(detect_kind(upload(data)), "image")

    def test_other_iso_media_brands_are_not_images(self):
        data = b"\x00\x00\x00\x1cftypmp42" + b"\x00" * 16
        self.assertIsNone(detect_kind(upload(data)))

    def test_pdf(self):
        self.assertEqual(detect_kind(upload(make_pdf_bytes())), "pdf")

    def test_text(self):
        self.assertEqual(detect_kind(upload(RECEIPT_TEXT.encode())), "text")
        self.assertEqual(detect_kind(upload(RECEIPT_TEXT.encode("cp1251"))), "text")

    def test_binary_is_unknown(self):
        for data in (b"\x00\x01\x02\x03", b"PK\x03\x04zip", b"abc\x1b[0m", b""):
            with self.subTest(data=data):
                self.assertIsNone(detect_kind(upload(data)))

    def test_filename_and_content_type_are_ignored(self):
        pdf = upload(make_pdf_bytes(), name="receipt.jpg", content_type="image/jpeg")
        self.assertEqual(detect_kind(pdf), "pdf")
        image = upload(make_image_bytes(), name="a.pdf", content_type="application/pdf")
        self.assertEqual(detect_kind(image), "image")

    def test_leaves_the_file_at_the_start(self):
        file = upload(make_pdf_bytes())
        detect_kind(file)
        self.assertEqual(file.tell(), 0)


class RejectionMixin:
    def assert_rejected(self, file, code):
        with self.assertRaises(ValidationError) as ctx:
            prepare_receipt(file)
        self.assertEqual(ctx.exception.code, code)
        self.assertTrue(ctx.exception.messages[0])
        return ctx.exception


class PrepareReceiptTests(RejectionMixin, SimpleTestCase):
    def test_image_is_converted_to_jpeg(self):
        data = make_image_bytes(format="PNG")
        receipt, content = prepare_receipt(upload(data, "a.png", "image/png"))
        self.assertEqual(receipt.kind, "image")
        self.assertEqual(receipt.mime_type, "image/jpeg")
        self.assertTrue(receipt.data.startswith(b"\xff\xd8\xff"))
        self.assertIsNone(receipt.text)
        self.assertEqual(content.name, "receipt.jpg")
        self.assertEqual(content.read(), receipt.data)

    def test_corrupt_image(self):
        self.assert_rejected(upload(b"\xff\xd8\xffnot really"), "invalid_image")

    def test_unknown_binary(self):
        self.assert_rejected(upload(b"\x00\x01\x02binary"), "unsupported_type")

    @override_settings(RECEIPT_MAX_UPLOAD_MB=0.001)
    def test_size_limit_applies_to_every_kind(self):
        big_pdf = make_pdf_bytes(lines=["x" * 80] * 20)
        self.assertGreater(len(big_pdf), 1024 * 1024 * 0.001)
        error = self.assert_rejected(upload(big_pdf), "too_large")
        self.assertIn("0.001", error.messages[0])

    @override_settings(RECEIPT_ALLOWED_TYPES={"image"})
    def test_disallowed_kinds(self):
        self.assert_rejected(upload(make_pdf_bytes()), "unsupported_type")
        self.assert_rejected(upload(RECEIPT_TEXT.encode()), "unsupported_type")
        receipt, _content = prepare_receipt(upload(make_image_bytes()))
        self.assertEqual(receipt.kind, "image")


class PreparePdfTests(RejectionMixin, SimpleTestCase):
    def test_pdf_is_stored_as_uploaded(self):
        data = make_pdf_bytes()
        receipt, content = prepare_receipt(upload(data, "r.pdf", "application/pdf"))
        self.assertEqual(receipt.kind, "pdf")
        self.assertEqual(receipt.mime_type, "application/pdf")
        self.assertEqual(receipt.data, data)
        self.assertIsNone(receipt.text)
        self.assertEqual(content.name, "receipt.pdf")
        self.assertEqual(content.read(), data)

    def test_pdf_renamed_to_jpg_is_a_pdf(self):
        receipt, content = prepare_receipt(
            upload(make_pdf_bytes(), "receipt.jpg", "image/jpeg")
        )
        self.assertEqual(receipt.kind, "pdf")
        self.assertEqual(content.name, "receipt.pdf")

    def test_html_renamed_to_pdf_is_rejected(self):
        for html in (
            b"<!DOCTYPE html><html><script>alert(1)</script></html>",
            b"  <html><body>Total 12.34</body></html>",
            b"\xef\xbb\xbf<script>alert(1)</script>",
            b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'/>",
            b"<?xml version='1.0'?><x/>",
        ):
            with self.subTest(html=html):
                file = upload(html, "receipt.pdf", "application/pdf")
                self.assert_rejected(file, "unsupported_type")

    def test_script_renamed_to_pdf_is_never_a_pdf(self):
        # Plain JavaScript can't be told apart from a text receipt. It's
        # treated as text: stored as .txt and only ever served as a
        # sandboxed text/plain download.
        script = b"fetch('/api/').then(r => r.text()).then(alert);"
        receipt, content = prepare_receipt(
            upload(script, "receipt.pdf", "application/pdf")
        )
        self.assertEqual(receipt.kind, "text")
        self.assertEqual(content.name, "receipt.txt")

    def test_corrupt_pdf(self):
        for data in (
            b"%PDF-1.4\ngarbage",
            b"%PDF-",
            make_pdf_bytes()[:60],
        ):
            with self.subTest(data=data[:20]):
                self.assert_rejected(upload(data), "invalid_file")

    def test_unexpected_parser_errors_are_invalid_file(self):
        with mock.patch.object(
            documents, "_open_pdf", side_effect=RecursionError("deep")
        ):
            self.assert_rejected(upload(make_pdf_bytes()), "invalid_file")

    def test_pdf_without_pages_is_invalid(self):
        self.assert_rejected(upload(make_pdf_bytes(pages=0)), "invalid_file")

    def test_encrypted_pdf(self):
        data = make_encrypted_pdf_bytes(password="secret")
        self.assert_rejected(upload(data), "encrypted_pdf")

    @override_settings(RECEIPT_MAX_PDF_PAGES=5)
    def test_page_limit(self):
        receipt, _content = prepare_receipt(upload(make_pdf_bytes(pages=5)))
        self.assertEqual(receipt.kind, "pdf")
        error = self.assert_rejected(upload(make_pdf_bytes(pages=6)), "too_many_pages")
        self.assertIn("5", error.messages[0])

    def test_default_page_limit_is_five(self):
        from django.conf import settings

        self.assertEqual(settings.RECEIPT_MAX_PDF_PAGES, 5)


class PrepareTextTests(RejectionMixin, SimpleTestCase):
    def prepare_text(self, data):
        receipt, content = prepare_receipt(upload(data, "r.txt", "text/plain"))
        self.assertEqual(receipt.kind, "text")
        self.assertEqual(receipt.mime_type, "text/plain")
        self.assertEqual(content.name, "receipt.txt")
        self.assertEqual(content.read(), receipt.text.encode("utf-8"))
        self.assertEqual(receipt.data, receipt.text.encode("utf-8"))
        return receipt.text

    def test_utf8(self):
        self.assertEqual(self.prepare_text(RECEIPT_TEXT.encode()), RECEIPT_TEXT.strip())

    def test_utf8_with_bom(self):
        text = self.prepare_text(b"\xef\xbb\xbf" + "Café 3,50 €".encode())
        self.assertEqual(text, "Café 3,50 €")

    def test_cp1251_cyrillic(self):
        text = self.prepare_text("Хляб 1,20 лв.\nОБЩО 1,20".encode("cp1251"))
        self.assertEqual(text, "Хляб 1,20 лв.\nОБЩО 1,20")

    def test_latin1(self):
        # 0x98 isn't defined in cp1251, so this falls through to latin-1.
        text = self.prepare_text("Crème brûlée ø".encode("latin-1") + b" \x98")
        self.assertEqual(text, "Crème brûlée ø")

    def test_line_endings_and_control_characters(self):
        text = self.prepare_text(b"Shop\r\nMilk\t1.00\rBread\x0c\nTOTAL\xc2\x85 2.00")
        self.assertEqual(text, "Shop\nMilk\t1.00\nBread\nTOTAL 2.00")

    def test_binary_is_rejected(self):
        for data in (
            b"TOTAL 12.34\x00\x00",
            "TOTAL".encode("utf-16"),
            b"text\x1b[31m with escapes",
        ):
            with self.subTest(data=data):
                self.assert_rejected(
                    upload(data, "r.txt", "text/plain"), "unsupported_type"
                )

    def test_blank_text_is_invalid(self):
        self.assert_rejected(
            upload(b" \n\t\r\n ", "r.txt", "text/plain"), "invalid_file"
        )

    @override_settings(RECEIPT_MAX_TEXT_KB=1)
    def test_size_limit(self):
        self.prepare_text(b"a" * 1024)
        error = self.assert_rejected(upload(b"a" * 1025), "too_large")
        self.assertIn("1 KB", error.messages[0])

    @override_settings(RECEIPT_MAX_TEXT_KB=1)
    def test_size_limit_is_enforced_on_the_content_not_the_reported_size(self):
        file = upload(b"a" * 1025)
        file.size = 10
        self.assert_rejected(file, "too_large")

    def test_default_size_limit_is_100_kb(self):
        self.prepare_text(b"a" * 100 * 1024)
        self.assert_rejected(upload(b"a" * (100 * 1024 + 1)), "too_large")


class ExtractPdfTextTests(SimpleTestCase):
    def test_text_layer(self):
        data = make_pdf_bytes(lines=("Kaufland", "TOTAL 45.90"), pages=2)
        text = extract_pdf_text(data)
        self.assertEqual(text.count("TOTAL 45.90"), 2)
        self.assertIn("Kaufland", text)

    def test_scan_without_text_layer(self):
        self.assertEqual(extract_pdf_text(make_pdf_bytes(lines=())).strip(), "")

    def test_broken_or_encrypted_pdf_has_no_text(self):
        self.assertEqual(extract_pdf_text(b"%PDF-1.4\ngarbage"), "")
        self.assertEqual(extract_pdf_text(make_encrypted_pdf_bytes()), "")

    @override_settings(RECEIPT_MAX_PDF_PAGES=5)
    def test_length_is_capped(self):
        with mock.patch.object(documents, "MAX_EXTRACTED_TEXT_CHARS", 30):
            text = extract_pdf_text(make_pdf_bytes(lines=["y" * 20] * 3, pages=3))
        self.assertEqual(len(text), 30)


class RenderPdfPagesTests(SimpleTestCase):
    def test_pages_are_rendered_as_jpegs_fitting_the_photo_size(self):
        pages = render_pdf_pages(make_pdf_bytes(lines=(), pages=2))

        self.assertEqual(len(pages), 2)
        for page in pages:
            with Image.open(BytesIO(page)) as image:
                self.assertEqual(image.format, "JPEG")
                # The 300x400 pt page is scaled to fit 1600 px.
                self.assertEqual(image.size, (1200, 1600))

    @override_settings(RECEIPT_MAX_PDF_PAGES=2)
    def test_page_count_is_capped(self):
        self.assertEqual(len(render_pdf_pages(make_pdf_bytes(pages=3))), 2)

    def test_a_page_that_fails_to_render_means_no_images(self):
        import pypdfium2 as pdfium

        document = mock.MagicMock()
        document.__len__.return_value = 2
        document.__getitem__.side_effect = pdfium.PdfiumError("render failed")
        with mock.patch.object(pdfium, "PdfDocument", return_value=document):
            self.assertEqual(render_pdf_pages(b"%PDF-"), [])
        document.close.assert_called_once_with()

    def test_broken_or_encrypted_pdf_renders_nothing(self):
        self.assertEqual(render_pdf_pages(b"%PDF-1.4\ngarbage"), [])
        self.assertEqual(render_pdf_pages(make_encrypted_pdf_bytes()), [])


class ReceiptInputTests(SimpleTestCase):
    def test_mime_type_follows_the_kind(self):
        self.assertEqual(ReceiptInput("image", b"x").mime_type, "image/jpeg")
        self.assertEqual(ReceiptInput("pdf", b"x").mime_type, "application/pdf")
        self.assertEqual(ReceiptInput("text", b"x", "x").mime_type, "text/plain")
        image = ReceiptInput("image", b"x", mime_type="image/png")
        self.assertEqual(image.mime_type, "image/png")

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            ReceiptInput("html", b"x")

    def test_repr_hides_the_content(self):
        receipt = ReceiptInput("text", b"secret total", "secret total")
        self.assertNotIn("secret", repr(receipt))
