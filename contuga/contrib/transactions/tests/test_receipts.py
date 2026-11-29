import os
from unittest import mock

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from contuga.contrib.receipts.tests.helpers import PrivateMediaMixin, make_upload
from contuga.contrib.transactions.constants import EXPENDITURE
from contuga.contrib.transactions.models import Transaction
from contuga.mixins import TestMixin


class ReceiptTestBase(PrivateMediaMixin, TestCase, TestMixin):
    def setUp(self):
        super().setUp()
        self.user = self.create_user()
        self.category = self.create_category()
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.client.force_login(self.user)

    def form_data(self, **extra):
        data = {
            "type": EXPENDITURE,
            "amount": "10.00",
            "account": self.account.pk,
            "category": self.category.pk,
            "description": "Groceries",
        }
        data.update(extra)
        return data

    def create_with_receipt(self):
        response = self.client.post(
            reverse("transactions:create"), self.form_data(receipt=make_upload())
        )
        self.assertEqual(response.status_code, 302)
        return Transaction.objects.get()

    def files(self):
        found = []
        for root, _dirs, names in os.walk(self.private_root):
            found.extend(os.path.join(root, name) for name in names)
        return found


class ReceiptStorageTests(ReceiptTestBase):
    def test_create_without_receipt(self):
        response = self.client.post(reverse("transactions:create"), self.form_data())
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Transaction.objects.get().receipt)
        self.assertEqual(self.files(), [])

    def test_create_with_receipt_stores_processed_jpeg(self):
        transaction = self.create_with_receipt()

        name = transaction.receipt.name
        self.assertRegex(name, rf"^receipts/{self.user.pk}/[0-9a-f-]{{36}}\.jpg$")
        self.assertNotIn("photo", name)
        path = os.path.join(self.private_root, name)
        self.assertTrue(os.path.exists(path))
        with open(path, "rb") as f:
            self.assertEqual(f.read(3), b"\xff\xd8\xff")

    def test_file_not_under_media_root(self):
        transaction = self.create_with_receipt()
        path = os.path.abspath(transaction.receipt.path)
        media_root = os.path.abspath(settings.MEDIA_ROOT) + os.sep
        self.assertFalse(path.startswith(media_root))
        self.assertTrue(path.startswith(os.path.abspath(self.private_root)))
        with self.assertRaises(ValueError):
            transaction.receipt.url

    def test_invalid_upload_is_form_error(self):
        bad = SimpleUploadedFile("a.jpg", b"nope", "image/jpeg")
        response = self.client.post(
            reverse("transactions:create"), self.form_data(receipt=bad)
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("receipt", response.context["form"].errors)
        self.assertEqual(Transaction.objects.count(), 0)

    def test_oversize_upload_rejected_before_decoding(self):
        with (
            self.settings(RECEIPT_MAX_UPLOAD_MB=0),
            mock.patch("contuga.contrib.receipts.images.Image.open") as image_open,
        ):
            response = self.client.post(
                reverse("transactions:create"), self.form_data(receipt=make_upload())
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("receipt", response.context["form"].errors)
        image_open.assert_not_called()
        self.assertFalse(Transaction.objects.exists())

    def test_replacing_deletes_old_file(self):
        transaction = self.create_with_receipt()
        old = transaction.receipt.path

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("transactions:update", args=[transaction.pk]),
                self.form_data(receipt=make_upload(size=(50, 50))),
            )
        self.assertEqual(response.status_code, 302)

        transaction.refresh_from_db()
        self.assertNotEqual(transaction.receipt.path, old)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(transaction.receipt.path))
        self.assertEqual(len(self.files()), 1)

    def test_update_without_new_file_keeps_receipt(self):
        transaction = self.create_with_receipt()
        path = transaction.receipt.path

        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse("transactions:update", args=[transaction.pk]),
                self.form_data(description="Changed"),
            )

        transaction.refresh_from_db()
        self.assertEqual(transaction.description, "Changed")
        self.assertEqual(transaction.receipt.path, path)
        self.assertTrue(os.path.exists(path))

    def test_clearing_deletes_file(self):
        transaction = self.create_with_receipt()
        old = transaction.receipt.path

        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse("transactions:update", args=[transaction.pk]),
                self.form_data(**{"receipt-clear": "on"}),
            )

        transaction.refresh_from_db()
        self.assertFalse(transaction.receipt)
        self.assertFalse(os.path.exists(old))

    def test_deleting_transaction_deletes_file(self):
        transaction = self.create_with_receipt()
        path = transaction.receipt.path

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("transactions:delete", args=[transaction.pk])
            )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(os.path.exists(path))

    def test_file_kept_until_commit(self):
        transaction = self.create_with_receipt()
        path = transaction.receipt.path

        with self.captureOnCommitCallbacks(execute=False):
            transaction.delete()
        self.assertTrue(os.path.exists(path))


class ReceiptViewTests(ReceiptTestBase):
    def setUp(self):
        super().setUp()
        self.transaction = self.create_with_receipt()
        self.url = reverse("transactions:receipt", args=[self.transaction.pk])

    def test_owner_gets_image(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertEqual(response["Content-Disposition"], "inline")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["Cache-Control"], "private, max-age=3600")
        content = b"".join(response.streaming_content)
        self.assertEqual(content[:3], b"\xff\xd8\xff")

    def test_other_user_gets_404(self):
        other = self.create_user(email="richard.roe@example.com")
        self.client.force_login(other)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_no_receipt_gets_404(self):
        transaction = self.create_transaction()
        url = reverse("transactions:receipt", args=[transaction.pk])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_anonymous_redirected_to_login(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(settings.LOGIN_URL, response["Location"])

    def test_detail_page_shows_thumbnail(self):
        response = self.client.get(
            reverse("transactions:detail", args=[self.transaction.pk])
        )
        self.assertContains(response, f'<img src="{self.url}"')

    def test_detail_page_without_receipt_has_no_thumbnail(self):
        transaction = self.create_transaction()
        response = self.client.get(
            reverse("transactions:detail", args=[transaction.pk])
        )
        self.assertNotContains(response, "/receipt/")


class ReceiptSerializerTests(ReceiptTestBase):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def test_receipt_url_and_no_raw_path(self):
        transaction = self.create_with_receipt()

        response = self.api.get(reverse("transaction-detail", args=[transaction.pk]))
        data = response.json()
        self.assertEqual(
            data["receipt_url"],
            "http://testserver"
            + reverse("transactions:receipt", args=[transaction.pk]),
        )
        self.assertNotIn("receipt", data)
        self.assertNotIn("receipts/", str(data))

    def test_receipt_url_null_without_receipt(self):
        transaction = self.create_transaction()

        data = self.api.get(reverse("transaction-detail", args=[transaction.pk])).json()
        self.assertIsNone(data["receipt_url"])
