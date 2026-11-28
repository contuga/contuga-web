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


def receipt_upload_to(instance, filename):
    # The client-supplied filename is deliberately ignored.
    return f"receipts/{instance.author_id}/{uuid.uuid4()}.jpg"
