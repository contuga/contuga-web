from decimal import Decimal

from django.contrib.staticfiles.testing import LiveServerTestCase
from django.urls import reverse
from django.utils import timezone
from selenium.webdriver.common.by import By

from contuga.contrib.budgets.models import Budget
from contuga.contrib.notifications.models import Notification
from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
    shared_browser,
)


class NotificationsTestCase(LiveServerTestCase, TestMixin, EndToEndTestMixin):
    server_thread_class = SingleThreadedLiveServerThread

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.selenium = shared_browser()

    def setUp(self):
        self.user_email = "john.doe@example.com"
        self.user_password = "password"
        self.user = self.create_user(email=self.user_email, password=self.user_password)
        euro = self.create_currency(name="Euro", code="EUR")
        account = self.create_account(name="Wallet", currency=euro)
        food = self.create_category(name="Groceries", author=self.user)
        Budget.objects.create(
            author=self.user, category=food, currency=euro, amount=Decimal("100")
        )
        self.create_expenditure(
            amount=Decimal("130"),
            account=account,
            category=food,
            date=timezone.localdate(),
        )

    def test_reminders_in_the_app(self):
        self.selenium.get(self.live_server_url)
        self.login()

        bell = self.selenium.find_element(By.ID, "notificationsLink")
        self.assertEqual(self.find_now(bell, By.CSS_SELECTOR, ".badge"), [])

        self.click_and_wait_for_next_page(bell)

        notices = self.selenium.find_element(By.ID, "notifications")
        self.assertIn("Budget over", notices.text)
        self.assertIn("Groceries is over budget for", notices.text)
        self.assertIn("130.00 of 100.00 EUR (130.0%)", notices.text)
        self.assertIsNotNone(Notification.objects.get().read_at)

        self.click_and_wait_for_next_page(
            notices.find_element(By.LINK_TEXT, "Budget over")
        )
        self.assertTrue(self.selenium.current_url.endswith(reverse("budgets:list")))

    def test_unread_count_in_the_bell(self):
        Notification.objects.create(
            user=self.user,
            kind="payment_due",
            key="music",
            data={
                "description": "Music",
                "currency": "EUR",
                "amount": "9.99",
                "due": timezone.localdate().isoformat(),
            },
        )

        self.selenium.get(self.live_server_url)
        self.login()

        badge = self.selenium.find_element(By.CSS_SELECTOR, "#notificationsLink .badge")
        self.assertEqual(badge.text, "1")

    def test_turn_on_email_reminders(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('settings:update')}")

        checkbox = self.selenium.find_element(By.NAME, "email_reminders")
        self.selenium.execute_script("arguments[0].scrollIntoView();", checkbox)
        checkbox.click()
        self.click_and_wait_for_next_page(
            self.selenium.find_element(
                By.CSS_SELECTOR, 'main form button[type="submit"]'
            )
        )

        self.user.settings.refresh_from_db()
        self.assertTrue(self.user.settings.email_reminders)
