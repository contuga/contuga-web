import dataclasses
import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from contuga.contrib.receipts.documents import prepare_receipt
from contuga.contrib.receipts.exceptions import ReceiptError
from contuga.contrib.receipts.extractors import get_extractor
from contuga.contrib.receipts.suggestions import (
    build_form_suggestion,
    build_receipt_context,
)


def _json_default(value):
    return str(value)


class Command(BaseCommand):
    help = (
        "Read a receipt (a photo, a PDF or a text file) with the user's receipt "
        "scanning provider and print what was extracted and the suggested form "
        "values."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "receipt_path", help="A photo, a PDF or a text file of a receipt."
        )
        parser.add_argument("--user", required=True, help="The user's email.")

    def handle(self, *args, receipt_path, user, **options):
        path = Path(receipt_path)
        if not path.is_file():
            raise CommandError(f"No such file: {path}")

        UserModel = get_user_model()
        try:
            account = UserModel.objects.get(email=user)
        except UserModel.DoesNotExist:
            raise CommandError(f"No user with the email {user}.")

        with path.open("rb") as receipt_file:
            try:
                receipt, _content = prepare_receipt(receipt_file)
            except ValidationError as e:
                message = " ".join(e.messages)
                raise CommandError(f"The receipt could not be prepared: {message}")

        try:
            extractor = get_extractor(account)
            self.stderr.write(f"Using {extractor!r} for a {receipt.kind} receipt")
            parsed = extractor.extract(receipt, build_receipt_context(account))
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
