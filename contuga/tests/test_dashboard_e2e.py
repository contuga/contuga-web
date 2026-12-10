from datetime import timedelta
from decimal import Decimal

from dateutil.relativedelta import relativedelta
from django.contrib.staticfiles.testing import LiveServerTestCase
from django.utils import timezone
from selenium.webdriver.common.by import By
from selenium.webdriver.support.wait import WebDriverWait

from contuga.contrib.budgets.models import Budget
from contuga.contrib.currencies.models import ExchangeRate
from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
    shared_browser,
)


class DashboardTestCase(LiveServerTestCase, TestMixin, EndToEndTestMixin):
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
        dollar = self.create_currency(name="US Dollar", code="USD")
        self.user.settings.base_currency = euro
        self.user.settings.save()
        ExchangeRate.objects.create(
            author=self.user,
            from_currency=dollar,
            to_currency=euro,
            rate=Decimal("0.9"),
        )
        wallet = self.create_account(name="Wallet", currency=euro)
        travel = self.create_account(name="Travel card", currency=dollar)
        food = self.create_category(name="Groceries", author=self.user)
        Budget.objects.create(
            author=self.user, category=food, currency=euro, amount=Decimal("400")
        )
        today = timezone.localdate()
        self.create_income(amount=Decimal("2500"), account=wallet, date=today)
        self.create_expenditure(
            amount=Decimal("340"),
            account=wallet,
            category=food,
            description="Supermarket",
            date=today,
        )
        self.create_expenditure(
            amount=Decimal("100"), account=travel, description="Hotel", date=today
        )
        # Monthly, next due in three days.
        for months in (3, 2, 1, 0):
            self.create_expenditure(
                amount=Decimal("12.99"),
                account=wallet,
                description="Music streaming",
                date=today + timedelta(days=3) - relativedelta(months=months + 1),
            )

    def test_dashboard(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.click_and_wait_for_next_page(
            self.selenium.find_element(By.LINK_TEXT, "Dashboard")
        )

        body = self.selenium.find_element(By.TAG_NAME, "body").text
        self.assertIn("All currencies in Euro", body)
        self.assertIn("340.00 of 400.00 EUR", body)
        self.assertIn(
            "Music streaming",
            self.selenium.find_element(By.CSS_SELECTOR, ".dashboard-due").text,
        )
        self.assertIn(
            "Supermarket",
            self.selenium.find_element(By.CSS_SELECTOR, ".dashboard-recent").text,
        )

        sparkline = WebDriverWait(self.selenium, 10).until(
            lambda driver: driver.execute_script("""
                const canvas = document.querySelector('.net-worth-sparkline canvas');
                const chart = window.Chart && Chart.getChart(canvas);
                return chart && chart.data.datasets[0].data;
                """)
        )
        self.assertEqual(len(sparkline), 6)
        # 2500 - 340 - 4 x 12.99 EUR, and -100 USD at 0.9.
        self.assertAlmostEqual(sparkline[-1], 2018.04, places=2)
