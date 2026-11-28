import shutil
import tempfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image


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
