import os
import uuid

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateMediaStorage(FileSystemStorage):
    """Storage outside MEDIA_ROOT, with no public URL.

    The location is read from settings on every access (FileField evaluates
    callable storages only once), so override_settings works in tests.
    """

    def __init__(self):
        super().__init__(base_url=None)

    @property
    def base_location(self):
        return str(settings.PRIVATE_MEDIA_ROOT)

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    def url(self, name):
        raise ValueError("Private files have no public URL.")


private_storage = PrivateMediaStorage()


# Stored extension -> (content type, served inline). The protected view
# serves only these; anything else is a 404.
RECEIPT_EXTENSIONS = {
    "jpg": ("image/jpeg", True),
    "pdf": ("application/pdf", False),
    "txt": ("text/plain; charset=utf-8", False),
}


RECEIPT_KIND_BY_EXTENSION = {"jpg": "image", "pdf": "pdf", "txt": "text"}


def receipt_extension(name):
    """The lower-cased extension of a stored receipt name, or ""."""
    _root, ext = os.path.splitext(name or "")
    return ext[1:].lower()


def receipt_upload_to(instance, filename):
    """``receipts/<author_id>/<uuid4>.<jpg|pdf|txt>``.

    `filename` is the name `documents.prepare_receipt` gave the prepared file
    (``receipt.jpg``, ``receipt.pdf`` or ``receipt.txt``), so its extension
    reflects the detected kind. The client's original filename never gets
    here. Any other extension is refused.
    """
    ext = receipt_extension(filename)
    if ext not in RECEIPT_EXTENSIONS:
        raise ValueError(f"Unsupported receipt file extension: {ext!r}")
    return f"receipts/{instance.author_id}/{uuid.uuid4()}.{ext}"
