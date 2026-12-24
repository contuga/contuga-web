from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone, translation

from contuga.contrib.budgets.models import Budget
from contuga.mixins import TestMixin

from ..models import BUDGET_NEARLY_SPENT, BUDGET_OVER, PAYMENT_DUE, Notification


class NotificationViewsTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(currency=self.currency)
        self.client.force_login(self.user)

    def notice(self, kind=BUDGET_OVER, key="a", user=None, **data):
        defaults = {
            BUDGET_OVER: {
                "category": "Food",
                "currency": "EUR",
                "spent": "1234.50",
                "amount": "1000.00",
                "ratio": "123.5",
                "month": "2026-12-01",
            },
            PAYMENT_DUE: {
                "description": "Music",
                "currency": "EUR",
                "amount": "9.99",
                "due": "2026-12-12",
            },
        }[kind]
        return Notification.objects.create(
            user=user or self.user, kind=kind, key=key, data={**defaults, **data}
        )

    def test_str(self):
        self.assertEqual(str(self.notice(key="a")), f"{BUDGET_OVER} a for {self.user}")

    def test_messages(self):
        over = self.notice()
        due = self.notice(kind=PAYMENT_DUE, key="b")

        self.assertEqual(
            over.message(),
            "Food is over budget for December 2026: 1,234.50 of 1,000.00 EUR (123.5%).",
        )
        self.assertEqual(due.message(), "Music: 9.99 EUR due on 12/12/2026.")
        self.assertEqual(over.get_absolute_url(), reverse("budgets:list"))
        self.assertEqual(
            due.get_absolute_url(), f"{reverse('analytics:list')}?tab=recurring"
        )

    def test_message_of_a_nearly_spent_budget(self):
        notice = self.notice(spent="850.00", ratio="85.0")
        notice.kind = BUDGET_NEARLY_SPENT

        self.assertEqual(
            notice.message(),
            "Food is nearly spent for December 2026: 850.00 of 1,000.00 EUR (85.0%).",
        )

    def test_messages_in_bulgarian(self):
        with translation.override("bg"):
            self.assertIn("Food", self.notice().message())
            self.assertNotIn("over budget", self.notice(key="c").message())

    def test_list_shows_and_reads_the_notices(self):
        old = self.notice(key="old")
        old.read_at = timezone.now()
        old.save()
        new = self.notice(kind=PAYMENT_DUE, key="new")
        other_user = self.create_user(email="richard.roe@example.com")
        self.notice(key="theirs", user=other_user)

        response = self.client.get(reverse("notifications:list"))

        self.assertEqual(
            {notice.pk for notice in response.context["notifications"]},
            {old.pk, new.pk},
        )
        self.assertEqual(response.context["unread_ids"], {new.pk})
        self.assertContains(response, "Music: 9.99 EUR due on 12/12/2026.")
        new.refresh_from_db()
        self.assertIsNotNone(new.read_at)

    def test_list_creates_due_reminders(self):
        food = self.create_category(name="Food")
        Budget.objects.create(
            author=self.user, category=food, currency=self.currency, amount=100
        )
        self.create_expenditure(
            amount=Decimal("150"), category=food, date=timezone.localdate()
        )

        response = self.client.get(reverse("notifications:list"))

        self.assertEqual(
            [notice.kind for notice in response.context["notifications"]], [BUDGET_OVER]
        )

    def test_empty(self):
        response = self.client.get(reverse("notifications:list"))

        self.assertContains(response, "No notifications.")

    def test_requires_login(self):
        self.client.logout()

        self.assertEqual(
            self.client.get(reverse("notifications:list")).status_code, 302
        )

    def test_bell_shows_the_unread_count(self):
        self.notice(key="a")
        self.notice(key="b")

        response = self.client.get(reverse("budgets:list"))

        self.assertEqual(response.context["unread_notifications"], 2)
        self.assertContains(response, 'badge rounded-pill bg-danger">2<')

        response = self.client.get(reverse("notifications:list"))
        self.assertNotContains(response, "badge rounded-pill bg-danger")

        response = self.client.get(reverse("budgets:list"))
        self.assertEqual(response.context["unread_notifications"], 0)

    def test_no_bell_for_visitors(self):
        self.client.logout()

        response = self.client.get(reverse("pages:home"))

        self.assertNotIn("unread_notifications", response.context)
