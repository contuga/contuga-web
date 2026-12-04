from io import BytesIO
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from PIL import Image

from ..images import prepare_receipt_image
from .helpers import make_image_bytes


def open_result(content_file):
    return Image.open(BytesIO(content_file.read()))


class PrepareReceiptImageTests(SimpleTestCase):
    def upload(self, **kwargs):
        return SimpleUploadedFile("a.jpg", make_image_bytes(**kwargs), "image/jpeg")

    def test_returns_jpeg(self):
        result = open_result(prepare_receipt_image(self.upload()))
        self.assertEqual(result.format, "JPEG")
        self.assertEqual(result.mode, "RGB")

    def test_exif_and_gps_removed(self):
        exif = Image.Exif()
        exif[0x010F] = "Camera Inc"
        exif.get_ifd(0x8825)[1] = "N"  # GPSLatitudeRef
        exif.get_ifd(0x8825)[2] = (50.0, 0.0, 0.0)
        data = make_image_bytes(exif=exif)
        self.assertTrue(Image.open(BytesIO(data)).getexif().get_ifd(0x8825))

        result = open_result(
            prepare_receipt_image(SimpleUploadedFile("a.jpg", data, "image/jpeg"))
        )

        self.assertEqual(len(result.getexif()), 0)
        self.assertEqual(result.getexif().get_ifd(0x8825), {})
        self.assertNotIn("exif", result.info)

    def test_orientation_is_applied(self):
        exif = Image.Exif()
        exif[0x0112] = 6
        result = open_result(
            prepare_receipt_image(self.upload(size=(40, 30), exif=exif))
        )
        self.assertEqual(result.size, (30, 40))
        self.assertEqual(len(result.getexif()), 0)

    def test_large_image_downscaled(self):
        result = open_result(prepare_receipt_image(self.upload(size=(3200, 2400))))
        self.assertEqual(result.size, (1600, 1200))

    def test_rgba_png_converted(self):
        upload = SimpleUploadedFile(
            "a.png",
            make_image_bytes(mode="RGBA", format="PNG", color=(0, 0, 0, 0)),
            "image/png",
        )
        result = open_result(prepare_receipt_image(upload))
        self.assertEqual(result.format, "JPEG")
        self.assertEqual(result.mode, "RGB")
        # Fully transparent pixels end up white.
        self.assertGreater(min(result.getpixel((5, 5))), 250)

    def test_palette_png_converted(self):
        upload = SimpleUploadedFile(
            "a.png", make_image_bytes(mode="P", format="PNG", color=1), "image/png"
        )
        self.assertEqual(open_result(prepare_receipt_image(upload)).mode, "RGB")

    def test_non_image_rejected(self):
        upload = SimpleUploadedFile("a.jpg", b"not an image", "image/jpeg")
        with self.assertRaises(ValidationError) as ctx:
            prepare_receipt_image(upload)
        self.assertEqual(ctx.exception.code, "invalid_image")

    def test_truncated_image_rejected(self):
        data = make_image_bytes(size=(500, 500))[:200]
        upload = SimpleUploadedFile("a.jpg", data, "image/jpeg")
        with self.assertRaises(ValidationError):
            prepare_receipt_image(upload)

    @override_settings(RECEIPT_MAX_UPLOAD_MB=0.0001)
    def test_oversize_rejected(self):
        with self.assertRaises(ValidationError) as ctx:
            prepare_receipt_image(self.upload(size=(300, 300)))
        self.assertEqual(ctx.exception.code, "too_large")

    def test_decompression_bomb_rejected(self):
        upload = self.upload(size=(100, 100))
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1000):
            with self.assertRaises(ValidationError) as ctx:
                prepare_receipt_image(upload)
        self.assertEqual(ctx.exception.code, "too_many_pixels")

    def test_decompression_bomb_warning_rejected(self):
        upload = self.upload(size=(100, 100))
        # 100x100 = 10000 pixels: above the limit but below twice the limit.
        with mock.patch.object(Image, "MAX_IMAGE_PIXELS", 6000):
            with self.assertRaises(ValidationError) as ctx:
                prepare_receipt_image(upload)
        self.assertEqual(ctx.exception.code, "too_many_pixels")
