from django.test import TestCase
from django.urls import reverse

from contuga.contrib.receipts import constants as receipt_constants
from contuga.contrib.receipts.models import AIProviderCredential
from contuga.contrib.settings.models import Settings
from contuga.mixins import TestMixin


class ReceiptScanUITests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.category = self.create_category()
        self.transaction = self.create_transaction()
        self.client.force_login(self.user)

        self.parse_url = reverse("transactions:receipt_parse")
        self.settings_url = reverse("settings:detail")

    def enable_provider(self):
        AIProviderCredential.objects.create(
            user=self.user, provider=receipt_constants.CLAUDE
        )
        Settings.objects.filter(user=self.user).update(
            receipt_provider=receipt_constants.CLAUDE
        )

    def pages(self):
        return {
            "create": reverse("transactions:create"),
            "update": reverse(
                "transactions:update", kwargs={"pk": self.transaction.pk}
            ),
            "list": reverse("transactions:list"),
        }

    def test_scan_ui_rendered_when_provider_set(self):
        self.enable_provider()

        for name, url in self.pages().items():
            with self.subTest(page=name):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["receipt_scan_enabled"])
                self.assertContains(response, "data-receipt-scan-button")
                self.assertContains(response, "Scan receipt")
                self.assertContains(response, f'data-parse-url="{self.parse_url}"')
                # The tags returned by the scan are added through Tagify.
                self.assertContains(response, "tagify.addTags(names)")
                self.assertContains(response, "data-msg-tags=")
                self.assertContains(response, "Tags were added from the receipt.")
                # Photos, PDFs and text files are accepted.
                self.assertContains(
                    response,
                    "Scan a photo or screenshot of a receipt, a PDF or a text file.",
                )
                self.assertContains(
                    response, 'accept="image/*,application/pdf,text/plain"'
                )

    def test_tagify_instances_are_reachable_from_the_form_input(self):
        # The scan finds the instance as `input.tagify`; the pages that have a
        # tags input set it.
        self.enable_provider()
        for name in ("create", "update", "list"):
            with self.subTest(page=name):
                response = self.client.get(self.pages()[name])
                self.assertRegex(response.content.decode(), r"\.tagify = \w+")

    def test_setup_link_rendered_when_no_provider(self):
        for name, url in self.pages().items():
            with self.subTest(page=name):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.context["receipt_scan_enabled"])
                self.assertNotContains(response, "data-receipt-scan-button")
                self.assertNotContains(response, self.parse_url)
                self.assertContains(response, "Set up receipt scanning")
                self.assertContains(response, f'href="{self.settings_url}"')
                # Manual attachment is still available.
                self.assertContains(response, 'name="receipt"')
                self.assertContains(
                    response, 'accept="image/*,application/pdf,text/plain"'
                )
