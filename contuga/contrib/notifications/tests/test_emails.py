from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.core import mail
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from contuga.contrib.budgets.models import Budget
from contuga.contrib.imports.models import ImportBatch
from contuga.mixins import TestMixin

from ..emails import unsubscribe_token, user_from_unsubscribe_token
from ..models import Notification


@override_settings(SITE_URL="https://contuga.example")
class SendRemindersTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(currency=self.currency)
        self.food = self.create_category(name="Food")
        Budget.objects.create(
            author=self.user, category=self.food, currency=self.currency, amount=100
        )
        self.create_expenditure(
            amount=Decimal("150"), category=self.food, date=timezone.localdate()
        )
        self.user.settings.email_reminders = True
        self.user.settings.save()

    def send(self):
        out = StringIO()
        call_command("send_reminders", stdout=out)
        return out.getvalue()

    def test_unfinished_imports_are_deleted(self):
        stale = ImportBatch.objects.create(
            author=self.user, account=self.account, file_name="old.csv"
        )
        ImportBatch.objects.filter(pk=stale.pk).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        recent = ImportBatch.objects.create(
            author=self.user, account=self.account, file_name="new.csv"
        )

        output = self.send()

        self.assertIn("Deleted 1 unfinished imports.", output)
        self.assertEqual(list(ImportBatch.objects.all()), [recent])

    def test_emails_new_reminders_once(self):
        output = self.send()

        self.assertIn("Created 1 reminders and emailed 1 users.", output)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["john.doe@example.com"])
        self.assertEqual(message.subject, "Contuga: 1 reminder")
        self.assertIn("Food is over budget for", message.body)
        self.assertIn("https://contuga.example/en/budgets/", message.body)
        html, content_type = message.alternatives[0]
        self.assertEqual(content_type, "text/html")
        self.assertIn("Food is over budget for", html)
        # The token is signed with the time, so it's read from the email.
        unsubscribe_url = message.extra_headers["List-Unsubscribe"][1:-1]
        prefix = "https://contuga.example" + reverse(
            "notifications:unsubscribe", args=["TOKEN"]
        ).replace("TOKEN/", "")
        self.assertTrue(unsubscribe_url.startswith(prefix))
        token = unsubscribe_url[len(prefix) :].rstrip("/")
        self.assertEqual(user_from_unsubscribe_token(token), self.user.pk)
        self.assertIn(unsubscribe_url, message.body)
        self.assertIsNotNone(Notification.objects.get().emailed_at)

        self.send()

        self.assertEqual(len(mail.outbox), 1)

    def test_only_users_who_opted_in(self):
        self.user.settings.email_reminders = False
        self.user.settings.save()

        output = self.send()

        self.assertIn("Created 1 reminders and emailed 0 users.", output)
        self.assertEqual(mail.outbox, [])
        # The notice is still there, in the app.
        self.assertIsNone(Notification.objects.get().emailed_at)

    def test_old_notices_arent_emailed(self):
        self.user.settings.email_reminders = False
        self.user.settings.save()
        self.send()
        Notification.objects.update(created_at=timezone.now() - timedelta(days=8))
        self.user.settings.email_reminders = True
        self.user.settings.save()

        self.send()

        self.assertEqual(mail.outbox, [])

    def test_in_the_users_email_language(self):
        self.user.settings.language = "bg"
        self.user.settings.save()

        self.send()

        message = mail.outbox[0]
        self.assertEqual(message.subject, "Contuga: 1 напомняне")
        self.assertIn("Спрете тези имейли", message.alternatives[0][0])
        self.assertNotIn("over budget", message.body)
        self.assertIn("/bg/budgets/", message.body)

    @override_settings(SITE_URL="http://localhost:8000", DEBUG=False)
    def test_needs_the_site_url(self):
        with self.assertRaisesMessage(CommandError, "SITE_URL"):
            self.send()


class UnsubscribeTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.user.settings.email_reminders = True
        self.user.settings.save()
        self.url = reverse(
            "notifications:unsubscribe", args=[unsubscribe_token(self.user)]
        )

    def test_opening_the_link_only_asks(self):
        response = self.client.get(self.url)

        self.assertContains(response, "Stop getting reminder emails?")
        self.user.settings.refresh_from_db()
        self.assertTrue(self.user.settings.email_reminders)

    def test_confirming_turns_the_emails_off_without_logging_in(self):
        response = self.client.post(self.url)

        self.assertContains(response, 'id="unsubscribed"')
        self.user.settings.refresh_from_db()
        self.assertFalse(self.user.settings.email_reminders)

    def test_a_forged_token_is_rejected(self):
        url = reverse("notifications:unsubscribe", args=[f"{self.user.pk}:forged"])

        self.assertEqual(self.client.post(url).status_code, 404)
        self.user.settings.refresh_from_db()
        self.assertTrue(self.user.settings.email_reminders)
