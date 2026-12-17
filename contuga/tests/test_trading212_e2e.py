from decimal import Decimal

from django.contrib.staticfiles.testing import LiveServerTestCase
from django.core.cache import cache
from django.urls import reverse
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select, WebDriverWait

from contuga.contrib.trading212.tests.utils import (
    FakeTrading212,
    Trading212Mixin,
    dividend,
    item,
)
from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
    shared_browser,
)


class Trading212TestCase(
    LiveServerTestCase, TestMixin, EndToEndTestMixin, Trading212Mixin
):
    server_thread_class = SingleThreadedLiveServerThread

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.selenium = shared_browser()

    def setUp(self):
        cache.clear()
        self.user_email = "john.doe@example.com"
        self.user_password = "password"
        self.user = self.create_user(email=self.user_email, password=self.user_password)
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Broker", currency=self.currency)
        self.create_connection()
        self.use(
            FakeTrading212(
                [item("t3", "-5", type="WITHDRAW"), item("t2", "20"), item("t1", "10")],
                [dividend("d1", "2.50")],
            )
        )

    def find(self, selector):
        return self.selenium.find_element(By.CSS_SELECTOR, selector)

    def test_sync_and_import(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('trading212:detail')}")

        self.find("#sync").click()
        WebDriverWait(self.selenium, 10).until(
            lambda browser: browser.find_elements(By.CSS_SELECTOR, "#currencies")
        )
        self.assertIn("1,200.50 EUR", self.find("#snapshot").text)
        self.assertIn("4 waiting", self.find("#currencies").text)

        self.click_and_wait_for_next_page(
            self.find(f"a[href$='{reverse('trading212:accounts')}']")
        )
        Select(self.find("[name=EUR]")).select_by_visible_text("Broker")
        self.click_and_wait_for_next_page(self.find("#accountsForm [type=submit]"))
        self.click_and_wait_for_next_page(self.find("#drafts a"))
        self.assertIn("4 new", self.find("#importSummary").text)
        self.click_and_wait_for_next_page(self.find("#previewForm [type=submit]"))

        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("27.50"))
