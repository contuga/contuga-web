import io
import json
import os
import tempfile

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from PIL import Image

from contuga.contrib.categories.constants import EXPENDITURE
from contuga.mixins import TestMixin

from .helpers import make_pdf_bytes


@override_settings(RECEIPT_EXTRACTOR_OVERRIDE="fake")
class TryReceiptCommandTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.user.categories.all().delete()  # Drop the default categories.
        self.currency = self.create_currency(code="BGN")
        self.account = self.create_account(name="Wallet")
        self.category = self.create_category(name="Food", transaction_type=EXPENDITURE)

        handle, self.path = tempfile.mkstemp(suffix=".jpg")
        os.close(handle)
        Image.new("RGB", (40, 60), "white").save(self.path, format="JPEG")
        self.addCleanup(os.remove, self.path)

    def run_command(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        call_command("try_receipt", *args, stdout=stdout, stderr=stderr)
        return stdout.getvalue(), stderr.getvalue()

    def test_prints_receipt_and_suggestion(self):
        stdout, stderr = self.run_command(self.path, "--user", self.user.email)
        self.assertIn("FakeExtractor", stderr)

        parsed_text, suggestion_text = stdout.split("Form suggestion:")
        parsed = json.loads(parsed_text.replace("Parsed receipt:", ""))
        suggestion = json.loads(suggestion_text)

        self.assertEqual(parsed["merchant"], "Fake Market")
        self.assertEqual(parsed["total"], "12.34")
        self.assertEqual(parsed["category_id"], str(self.category.pk))
        self.assertEqual(suggestion["fields"]["amount"], "12.34")
        self.assertEqual(suggestion["fields"]["account"], str(self.account.pk))
        self.assertEqual(suggestion["fields"]["category"], str(self.category.pk))
        self.assertEqual(parsed["merchant_tag"], "Fake Market")
        self.assertEqual(suggestion["fields"]["tags"], ["Fake Market"])

    def test_respects_the_users_receipt_settings(self):
        self.user.settings.receipt_fill_category = False
        self.user.settings.receipt_fill_tags = False
        self.user.settings.save()
        stdout, _stderr = self.run_command(self.path, "--user", self.user.email)
        parsed_text, suggestion_text = stdout.split("Form suggestion:")
        parsed = json.loads(parsed_text.replace("Parsed receipt:", ""))
        suggestion = json.loads(suggestion_text)
        self.assertIsNone(parsed["category_id"])
        self.assertIsNone(parsed["merchant_tag"])
        self.assertNotIn("category", suggestion["fields"])
        self.assertNotIn("tags", suggestion["fields"])

    def write_temp(self, suffix, data):
        handle, path = tempfile.mkstemp(suffix=suffix)
        os.close(handle)
        self.addCleanup(os.remove, path)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_text_file(self):
        path = self.write_temp(".txt", "Fake Market\nTOTAL 12.34".encode("cp1251"))
        stdout, stderr = self.run_command(path, "--user", self.user.email)
        self.assertIn("text receipt", stderr)
        suggestion = json.loads(stdout.split("Form suggestion:")[1])
        self.assertEqual(suggestion["fields"]["amount"], "12.34")

    def test_pdf_file(self):
        path = self.write_temp(".pdf", make_pdf_bytes())
        _stdout, stderr = self.run_command(path, "--user", self.user.email)
        self.assertIn("pdf receipt", stderr)

    def test_invalid_file(self):
        path = self.write_temp(".pdf", b"\x00\x01binary")
        with self.assertRaisesMessage(CommandError, "could not be prepared"):
            self.run_command(path, "--user", self.user.email)

    def test_unknown_user(self):
        with self.assertRaises(CommandError):
            self.run_command(self.path, "--user", "nobody@example.com")

    def test_missing_file(self):
        with self.assertRaises(CommandError):
            self.run_command(self.path + ".missing", "--user", self.user.email)

    @override_settings(RECEIPT_EXTRACTOR_OVERRIDE=None)
    def test_not_configured(self):
        with self.assertRaisesMessage(CommandError, "NotConfigured"):
            self.run_command(self.path, "--user", self.user.email)
