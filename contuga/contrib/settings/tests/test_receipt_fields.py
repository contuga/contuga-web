from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from contuga.contrib.receipts import constants as receipt_constants
from contuga.contrib.receipts.models import AIProviderCredential
from contuga.mixins import TestMixin

from ..models import RECEIPT_INSTRUCTIONS_MAX_LENGTH, Settings


class ReceiptSettingsTestBase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.settings = Settings.objects.get(user=self.user)
        self.client.force_login(self.user)
        self.url = reverse("settings:update")

    def post(self, **overrides):
        data = {
            "transactions_per_page": self.settings.transactions_per_page,
            "language": "en",
            "receipt_provider": "",
            **overrides,
        }
        return self.client.post(self.url, data=data)


class ReceiptSettingsDefaultsTests(ReceiptSettingsTestBase):
    def test_defaults(self):
        self.assertTrue(self.settings.receipt_fill_category)
        self.assertTrue(self.settings.receipt_fill_tags)
        self.assertEqual(self.settings.receipt_instructions, "")

    def test_instructions_limit_is_1000(self):
        self.assertEqual(RECEIPT_INSTRUCTIONS_MAX_LENGTH, 1000)


class ReceiptSettingsFormTests(ReceiptSettingsTestBase):
    def test_form_shows_the_fields_with_help_text(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        for name in (
            "receipt_fill_category",
            "receipt_fill_tags",
            "receipt_instructions",
        ):
            self.assertIn(name, form.fields)
            self.assertContains(response, f'name="{name}"')
        self.assertIn(
            "Restaurants and cafés", form.fields["receipt_instructions"].help_text
        )
        self.assertIn("1000", str(form.fields["receipt_instructions"].help_text))
        self.assertContains(response, 'maxlength="1000"')

    def test_saves_the_new_fields(self):
        response = self.post(
            receipt_fill_category="on",
            receipt_instructions="Write descriptions in English.",
        )
        self.assertRedirects(response, reverse("settings:detail"))
        self.settings.refresh_from_db()
        self.assertTrue(self.settings.receipt_fill_category)
        self.assertFalse(self.settings.receipt_fill_tags)
        self.assertEqual(
            self.settings.receipt_instructions, "Write descriptions in English."
        )

    def test_both_switches_can_be_turned_off_and_on(self):
        self.post()
        self.settings.refresh_from_db()
        self.assertFalse(self.settings.receipt_fill_category)
        self.assertFalse(self.settings.receipt_fill_tags)

        self.post(receipt_fill_category="on", receipt_fill_tags="on")
        self.settings.refresh_from_db()
        self.assertTrue(self.settings.receipt_fill_category)
        self.assertTrue(self.settings.receipt_fill_tags)

    def test_instructions_are_optional(self):
        self.settings.receipt_instructions = "Something"
        self.settings.save()
        self.assertEqual(self.post().status_code, 302)
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.receipt_instructions, "")

    def test_instructions_of_exactly_the_limit_are_accepted(self):
        text = "x" * RECEIPT_INSTRUCTIONS_MAX_LENGTH
        self.assertEqual(self.post(receipt_instructions=text).status_code, 302)
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.receipt_instructions, text)

    def test_instructions_over_the_limit_are_rejected(self):
        text = "x" * (RECEIPT_INSTRUCTIONS_MAX_LENGTH + 1)
        response = self.post(receipt_instructions=text)
        self.assertEqual(response.status_code, 200)
        self.assertIn("receipt_instructions", response.context["form"].errors)
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.receipt_instructions, "")


class ReceiptSettingsModelTests(ReceiptSettingsTestBase):
    def test_full_clean_enforces_the_limit(self):
        self.settings.receipt_instructions = "x" * 1001
        with self.assertRaises(ValidationError) as cm:
            self.settings.full_clean()
        self.assertIn("receipt_instructions", cm.exception.message_dict)

        self.settings.receipt_instructions = "x" * 1000
        self.settings.full_clean()


class ReceiptSettingsDetailTests(ReceiptSettingsTestBase):
    def test_detail_shows_the_fields(self):
        self.settings.receipt_fill_tags = False
        self.settings.receipt_instructions = "Ignore deposit lines.\nSecond <b>line</b>"
        self.settings.save()
        response = self.client.get(reverse("settings:detail"))
        self.assertContains(response, "Fill in the category from receipts")
        self.assertContains(response, "Fill in tags from receipts")
        self.assertContains(response, "Receipt scanning instructions")
        self.assertContains(
            response, "Ignore deposit lines.<br>Second &lt;b&gt;line&lt;/b&gt;"
        )


class ReceiptSettingsApiTests(ReceiptSettingsTestBase):
    def setUp(self):
        super().setUp()
        self.api = APIClient()
        token, _ = Token.objects.get_or_create(user=self.user)
        self.api.credentials(HTTP_AUTHORIZATION="Token " + token.key)
        self.api_url = reverse("settings-detail", kwargs={"pk": self.user.pk})

    def test_patch(self):
        response = self.api.patch(
            self.api_url,
            {
                "receipt_fill_tags": False,
                "receipt_instructions": "Write in English.",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.settings.refresh_from_db()
        self.assertFalse(self.settings.receipt_fill_tags)
        self.assertTrue(self.settings.receipt_fill_category)
        self.assertEqual(self.settings.receipt_instructions, "Write in English.")

    def test_patch_provider_with_a_key(self):
        AIProviderCredential.objects.create(
            user=self.user, provider=receipt_constants.CLAUDE
        )

        response = self.api.patch(
            self.api_url, {"receipt_provider": receipt_constants.CLAUDE}, format="json"
        )

        self.assertEqual(response.status_code, 200)
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.receipt_provider, receipt_constants.CLAUDE)

    def test_patch_provider_without_a_key(self):
        response = self.api.patch(
            self.api_url, {"receipt_provider": receipt_constants.CLAUDE}, format="json"
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("receipt_provider", response.json())

    def test_str(self):
        self.assertEqual(str(self.settings), f"Settings of {self.user}")

    def test_patch_over_the_limit(self):
        response = self.api.patch(
            self.api_url, {"receipt_instructions": "x" * 1001}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("receipt_instructions", response.json())
