from django.contrib.staticfiles.testing import LiveServerTestCase
from django.urls import reverse
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions
from selenium.webdriver.support.ui import Select
from selenium.webdriver.support.wait import WebDriverWait

from contuga.contrib.categories.models import CategoryRule
from contuga.contrib.transactions.constants import EXPENDITURE
from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
    shared_browser,
)


class CategoryRuleSuggestionTestCase(LiveServerTestCase, TestMixin, EndToEndTestMixin):
    server_thread_class = SingleThreadedLiveServerThread

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.selenium = shared_browser()

    def setUp(self):
        self.user_email = "john.doe@example.com"
        self.user_password = "password"
        self.user = self.create_user(email=self.user_email, password=self.user_password)
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(currency=self.currency)
        self.create_category(name="Other", transaction_type=EXPENDITURE)
        self.groceries = self.create_category(
            name="Groceries", transaction_type=EXPENDITURE
        )
        rule = CategoryRule.objects.create(
            author=self.user, pattern="lidl", category=self.groceries
        )
        rule.tags.add(self.create_tag(name="food"))

    def wait(self):
        return WebDriverWait(self.selenium, 5)

    def test_a_rule_is_suggested_and_used_on_request(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('transactions:create')}")
        category = Select(self.selenium.find_element(By.NAME, "category"))
        category.select_by_visible_text("Other")

        self.selenium.find_element(By.ID, "id_description").send_keys("LIDL Sofia")

        box = self.wait().until(
            expected_conditions.visibility_of_element_located(
                (By.CSS_SELECTOR, "[data-rule-suggestion]")
            )
        )
        self.assertIn("Groceries · food", box.text)
        # Only a suggestion: nothing changes until it is used.
        self.assertEqual(category.first_selected_option.text, "Other")

        box.find_element(By.CSS_SELECTOR, "[data-rule-suggestion-use]").click()

        self.assertEqual(category.first_selected_option.text, "Groceries")
        self.assertEqual(
            [tag.text for tag in self.selenium.find_elements(By.CSS_SELECTOR, "tag")],
            ["food"],
        )
        self.wait().until(expected_conditions.invisibility_of_element(box))
