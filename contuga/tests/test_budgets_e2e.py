from decimal import Decimal

from django.contrib.staticfiles.testing import LiveServerTestCase
from django.urls import reverse
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select

from contuga.contrib.budgets.models import Budget
from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
    shared_browser,
)


class SeleniumTestCase(LiveServerTestCase, TestMixin, EndToEndTestMixin):
    server_thread_class = SingleThreadedLiveServerThread

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.selenium = shared_browser()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()

    def setUp(self):
        self.user_email = "john.doe@example.com"
        self.user_password = "password"
        self.user = self.create_user(
            email=self.user_email,
            password=self.user_password,
        )
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(currency=self.currency)
        self.category = self.create_category(name="Groceries", author=self.user)

    def test_add_a_budget_and_see_the_months_spending(self):
        self.create_expenditure(amount=Decimal("90"), category=self.category)

        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('budgets:list')}")
        self.assertIn(
            "No budgets yet.", self.selenium.find_element(By.TAG_NAME, "body").text
        )

        self.click_and_wait_for_next_page(
            self.selenium.find_element(By.PARTIAL_LINK_TEXT, "Add budget")
        )
        Select(self.selenium.find_element(By.NAME, "category")).select_by_visible_text(
            "Groceries"
        )
        Select(self.selenium.find_element(By.NAME, "currency")).select_by_visible_text(
            str(self.currency)
        )
        self.selenium.find_element(By.NAME, "amount").send_keys("100")
        self.click_and_wait_for_next_page(
            self.selenium.find_element(
                By.CSS_SELECTOR, 'main form button[type="submit"]'
            )
        )

        self.assertTrue(Budget.objects.filter(category=self.category).exists())
        card = self.selenium.find_element(By.CSS_SELECTOR, "#budgets .card")
        self.assertIn("Groceries", card.text)
        self.assertIn("90.00 of 100.00 EUR", card.text)
        self.assertIn("10.00 EUR left", card.text)
        progress = card.find_element(By.CSS_SELECTOR, ".budget-progress")
        self.assertEqual(progress.get_attribute("data-status"), "nearly_spent")
        months = card.find_elements(By.CSS_SELECTOR, ".budget-month")
        self.assertEqual(len(months), 6)
        self.assertIn("Kept 5 of the last 5 months", card.text)
