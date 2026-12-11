from decimal import Decimal
from pathlib import Path

from django.contrib.staticfiles.testing import LiveServerTestCase
from django.core.cache import cache
from django.urls import reverse
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select

from contuga.contrib.categories.models import CategoryRule
from contuga.contrib.transactions.constants import EXPENDITURE
from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
    shared_browser,
)

FIXTURES = Path(__file__).parents[1] / "contrib" / "imports" / "tests" / "fixtures"


class StatementImportTestCase(LiveServerTestCase, TestMixin, EndToEndTestMixin):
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
        self.account = self.create_account(name="Revolut", currency=self.currency)
        self.groceries = self.create_category(
            name="Groceries", transaction_type=EXPENDITURE
        )
        CategoryRule.objects.create(
            author=self.user, pattern="lidl", category=self.groceries
        )

    def find(self, selector):
        return self.selenium.find_element(By.CSS_SELECTOR, selector)

    def test_import_a_statement_and_undo_it(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('imports:upload')}")
        Select(self.find("[name=account]")).select_by_visible_text("Revolut")
        self.find("[name=file]").send_keys(str(FIXTURES / "revolut.csv"))
        self.click_and_wait_for_next_page(self.find("#uploadForm [type=submit]"))

        self.assertIn("7 new · 3 skipped", self.find("#importSummary").text)
        rows = self.selenium.find_elements(By.CSS_SELECTOR, ".import-row")
        lidl = next(row for row in rows if "Lidl" in row.text)
        self.assertEqual(
            Select(lidl.find_element(By.TAG_NAME, "select")).first_selected_option.text,
            "Groceries",
        )
        transfer = next(row for row in rows if "Ivan Petrov" in row.text)
        transfer.find_element(By.CSS_SELECTOR, "[type=checkbox]").click()
        self.find("#id_tag").send_keys("november")
        self.click_and_wait_for_next_page(self.find("#previewForm [type=submit]"))

        self.assertIn("6 transactions were imported.", self.find("body").text)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("50.44"))
        self.assertEqual(
            self.user.transactions.get(description="Lidl").category, self.groceries
        )

        self.click_and_wait_for_next_page(
            self.selenium.find_element(By.PARTIAL_LINK_TEXT, "Undo this import")
        )
        self.click_and_wait_for_next_page(self.find("main form [type=submit]"))

        self.assertIn("6 transactions were deleted.", self.find("body").text)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("0"))
