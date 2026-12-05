from decimal import Decimal

from django.contrib.staticfiles.testing import LiveServerTestCase
from django.urls import reverse
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.webdriver import WebDriver

from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
)


class SeleniumTestCase(LiveServerTestCase, TestMixin, EndToEndTestMixin):
    server_thread_class = SingleThreadedLiveServerThread

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.selenium = WebDriver()
        cls.selenium.implicitly_wait(10)

    @classmethod
    def tearDownClass(cls):
        cls.selenium.quit()
        super().tearDownClass()

    def setUp(self):
        self.user_email = "john.doe@example.com"
        self.user_password = "password"
        self.user = self.create_user(
            email=self.user_email,
            password=self.user_password,
        )
        self.currency = self.create_currency(name="United States Dollar", code="USD")

    def get_charts(self):
        return self.selenium.execute_script("""
            return Object.values(Chart.instances).map((chart) => ({
                id: chart.canvas.id,
                type: chart.config.type,
                data: chart.data.datasets.map((dataset) => dataset.data),
            }));
            """)

    def test_charts_render_account_names_as_text(self):
        name = "</script><b>Savings</b>"
        account = self.create_account(name=name, currency=self.currency)
        self.create_income(amount=Decimal("310"), account=account)
        self.create_expenditure(amount=Decimal("100"), account=account)

        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('analytics:list')}")

        heading = self.selenium.find_element(By.CSS_SELECTOR, "#chartContainer h2")
        self.assertEqual(heading.text, f"{name} - {self.currency.name}")
        self.assertEqual(heading.find_elements(By.TAG_NAME, "b"), [])

        charts = sorted(self.get_charts(), key=lambda chart: chart["type"])
        self.assertEqual(
            [(chart["id"], chart["type"]) for chart in charts],
            [
                (f"barChart{account.pk}-USD", "bar"),
                (f"lineChart{account.pk}-USD", "line"),
            ],
        )
        self.assertEqual(Decimal(charts[1]["data"][0][-1]), Decimal("210"))

    def test_balance_line_for_account_with_zero_balance(self):
        account = self.create_account(name="Wallet", currency=self.currency)
        self.create_income(amount=Decimal("100"), account=account)
        self.create_expenditure(amount=Decimal("100"), account=account)

        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('analytics:list')}")

        self.selenium.find_element(By.CSS_SELECTOR, "#chartContainer canvas")
        line_chart = next(
            chart for chart in self.get_charts() if chart["type"] == "line"
        )
        balances = line_chart["data"][0]
        self.assertEqual(len(balances), 6)
        self.assertEqual(Decimal(balances[-1]), Decimal("0"))
