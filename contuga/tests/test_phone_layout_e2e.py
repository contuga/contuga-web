from datetime import timedelta
from decimal import Decimal

from django.contrib.staticfiles.testing import LiveServerTestCase
from django.urls import reverse
from django.utils import timezone
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions
from selenium.webdriver.support.wait import WebDriverWait

from contuga.contrib.budgets.models import Budget
from contuga.contrib.categories.models import CategoryRule
from contuga.contrib.currencies.models import ExchangeRate
from contuga.contrib.currencies.names import CURRENCY_NAMES
from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
    shared_browser,
)


class PhoneLayoutTestCase(LiveServerTestCase, TestMixin, EndToEndTestMixin):
    """The newer pages at a phone-sized width. 500px is the narrowest window
    Firefox allows, well below Bootstrap's md breakpoint (768px)."""

    server_thread_class = SingleThreadedLiveServerThread

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.selenium = shared_browser()
        cls.selenium.set_window_size(500, 900)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()

    def setUp(self):
        self.user_email = "john.doe@example.com"
        self.user_password = "password"
        self.user = self.create_user(email=self.user_email, password=self.user_password)
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.user.settings.base_currency = self.currency
        self.user.settings.save()
        self.create_currency(name="US Dollar", code="USD")
        for code in CURRENCY_NAMES:
            for days_ago in (30, 0):
                ExchangeRate.objects.create(
                    code=code,
                    rate=1,
                    date=timezone.localdate() - timedelta(days=days_ago),
                )
        account = self.create_account(name="Everyday wallet", currency=self.currency)
        category = self.create_category(
            name="Groceries and household", author=self.user
        )
        Budget.objects.create(
            author=self.user,
            category=category,
            currency=self.currency,
            amount=Decimal("400"),
        )
        self.create_income(amount=Decimal("3200"), account=account)
        self.create_expenditure(
            amount=Decimal("350"),
            account=account,
            category=category,
            description="Supermarket weekly shopping",
        )
        CategoryRule.objects.create(
            author=self.user, pattern="supermarket", category=self.create_category()
        )

    def visit(self, url):
        self.selenium.get(f"{self.live_server_url}{url}")

    def assert_no_sideways_scrolling(self):
        scroll_width, viewport_width = self.selenium.execute_script(
            "return [document.documentElement.scrollWidth, window.innerWidth]"
        )
        self.assertLessEqual(scroll_width, viewport_width)

    def test_pages_fit_the_screen(self):
        self.selenium.get(self.live_server_url)
        self.login()
        statistics = reverse("analytics:list")
        pages = [
            statistics,
            f"{statistics}?tab=spending",
            f"{statistics}?tab=accounts",
            f"{statistics}?tab=largest",
            f"{statistics}?tab=recurring",
            f"{reverse('transactions:list')}?description=market&type=expenditure",
            reverse("dashboard:index"),
            reverse("notifications:list"),
            reverse("budgets:list"),
            reverse("budgets:create"),
            reverse("goals:list"),
            reverse("goals:create"),
            reverse("currencies:rates"),
            reverse("currencies:rates-on-date"),
            reverse("currencies:rate-chart"),
            f"{reverse('currencies:rate-chart')}?base_currency=JPY&currencies=CHF"
            "&start_date=2026-01-01&end_date=2026-01-31",
            reverse("settings:detail"),
            reverse("categories:rules"),
            reverse("categories:rule-create"),
            f"{reverse('categories:rule-apply')}?replace=on",
            reverse("imports:upload"),
            reverse("imports:list"),
        ]

        for page in pages:
            with self.subTest(page):
                self.visit(page)
                self.assert_no_sideways_scrolling()

    def test_statistics_filters_fold_away_and_tabs_scroll(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.visit(f"{reverse('analytics:list')}?tab=recurring")

        form = self.selenium.find_element(By.ID, "filterForm")
        self.assertFalse(form.is_displayed())
        self.selenium.find_element(By.ID, "filtersToggle").click()
        WebDriverWait(self.selenium, 5).until(expected_conditions.visibility_of(form))

        tabs = self.selenium.find_element(By.CSS_SELECTOR, ".analytics-tabs")
        self.assertEqual(
            tabs.find_element(By.CSS_SELECTOR, ".active").text, "Recurring"
        )
        layout = self.selenium.execute_script("""
            const tabs = document.querySelector('.analytics-tabs');
            const box = tabs.getBoundingClientRect();
            const active = tabs.querySelector('.active').getBoundingClientRect();
            return {
                rows: new Set([...tabs.children].map((item) => item.offsetTop)).size,
                scrolls: tabs.scrollWidth > tabs.clientWidth,
                activeVisible: active.left >= box.left - 1 && active.right <= box.right + 1,
                pageScrollY: window.scrollY,
            };
            """)
        self.assertEqual(
            layout,
            {"rows": 1, "scrolls": True, "activeVisible": True, "pageScrollY": 0},
        )
