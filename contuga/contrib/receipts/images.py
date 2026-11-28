import warnings
from io import BytesIO

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_DIMENSION = 1600
JPEG_QUALITY = 85


def _get_size(file):
    size = getattr(file, "size", None)
    if size is not None:
        return size
    position = file.tell()
    file.seek(0, 2)
    size = file.tell()
    file.seek(position)
    return size


def prepare_receipt_image(file):
    """Validate and normalise an uploaded receipt photo.

    Returns a ContentFile with JPEG bytes: rotated according to EXIF, stripped of
    all metadata (including GPS), converted to RGB and downscaled.
    """
    max_mb = settings.RECEIPT_MAX_UPLOAD_MB
    if _get_size(file) > max_mb * 1024 * 1024:
        raise ValidationError(
            _("The image is too large. The maximum size is %(max_mb)s MB."),
            code="too_large",
            params={"max_mb": max_mb},
        )

    try:
        # Treat decompression bomb warnings (between 1x and 2x the pixel limit)
        # as errors; Pillow itself raises an error beyond 2x.
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)

            file.seek(0)
            with Image.open(file) as image:
                image.verify()

            file.seek(0)
            image = Image.open(file)
            image.load()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValidationError(
            _("The image has too many pixels."), code="too_many_pixels"
        ) from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError) as exc:
        raise ValidationError(
            _("Upload a valid image. The file is not an image or is corrupted."),
            code="invalid_image",
        ) from exc

    image = ImageOps.exif_transpose(image)

    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image, mask=image.getchannel("A"))
        image = background
    else:
        image = image.convert("RGB")

    image.thumbnail((MAX_DIMENSION, MAX_DIMENSION))

    output = BytesIO()
    # No exif/icc_profile is passed, so no metadata is written.
    image.save(output, format="JPEG", quality=JPEG_QUALITY, optimize=True)

    return ContentFile(output.getvalue(), name="receipt.jpg")
