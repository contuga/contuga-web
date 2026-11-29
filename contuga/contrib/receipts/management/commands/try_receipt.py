import dataclasses
import json
import mimetypes
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from contuga.contrib.receipts.exceptions import ReceiptError
from contuga.contrib.receipts.extractors import get_extractor
from contuga.contrib.receipts.suggestions import (
    build_form_suggestion,
    get_category_choices,
)

try:  # Added in Phase 3; send the raw file until it exists.
    from contuga.contrib.receipts.images import prepare_receipt_image
except ImportError:  # pragma: no cover
    prepare_receipt_image = None

RAW_MIME_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "GIF": "image/gif",
    "WEBP": "image/webp",
}


def _detect_mime_type(path):
    try:
        from PIL import Image

        with Image.open(path) as image:
            mime_type = RAW_MIME_TYPES.get(image.format)
    except Exception:
        mime_type = None
    return mime_type or mimetypes.guess_type(str(path))[0] or "image/jpeg"


def _json_default(value):
    return str(value)


class Command(BaseCommand):
    help = (
        "Read a receipt image with the user's receipt scanning provider and "
        "print what was extracted and the suggested form values."
    )

    def add_arguments(self, parser):
        parser.add_argument("image_path")
        parser.add_argument("--user", required=True, help="The user's email.")

    def handle(self, *args, image_path, user, **options):
        path = Path(image_path)
        if not path.is_file():
            raise CommandError(f"No such file: {path}")

        UserModel = get_user_model()
        try:
            account = UserModel.objects.get(email=user)
        except UserModel.DoesNotExist:
            raise CommandError(f"No user with the email {user}.")

        with path.open("rb") as image_file:
            if prepare_receipt_image is not None:
                try:
                    image_bytes, mime_type = prepare_receipt_image(image_file)
                except (ValidationError, ValueError, OSError) as e:
                    raise CommandError(f"The image could not be prepared: {e}")
            else:
                image_bytes, mime_type = image_file.read(), _detect_mime_type(path)

        try:
            extractor = get_extractor(account)
            self.stderr.write(f"Using {extractor!r}")
            parsed = extractor.extract(
                image_bytes, mime_type, get_category_choices(account)
            )
        except ReceiptError as e:
            raise CommandError(f"{type(e).__name__}: {e}")

        suggestion = build_form_suggestion(account, parsed)

        self.stdout.write("Parsed receipt:")
        self.stdout.write(
            json.dumps(
                dataclasses.asdict(parsed),
                indent=2,
                ensure_ascii=False,
                default=_json_default,
            )
        )
        self.stdout.write("Form suggestion:")
        self.stdout.write(
            json.dumps(suggestion, indent=2, ensure_ascii=False, default=_json_default)
        )
