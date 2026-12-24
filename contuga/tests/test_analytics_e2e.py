import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from dateutil.relativedelta import relativedelta
from django.contrib.staticfiles.testing import LiveServerTestCase
from django.urls import reverse
from django.utils import timezone
from selenium.webdriver.common.by import By
from selenium.webdriver.support.wait import WebDriverWait

from contuga.contrib.analytics.ask import services as ask_services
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
        self.currency = self.create_currency(name="United States Dollar", code="USD")

    def wait_for_charts(self):
        # The canvases are in the HTML, so finding one doesn't mean the
        # chart scripts have run yet.
        WebDriverWait(self.selenium, 10).until(
            lambda driver: driver.execute_script(
                "return typeof Chart !== 'undefined'"
                " && Object.keys(Chart.instances).length > 0"
            )
        )

    def get_charts(self):
        self.wait_for_charts()
        return self.selenium.execute_script("""
            return Object.values(Chart.instances).map((chart) => ({
                id: chart.canvas.id,
                type: (
                    chart.config.type === "bar" && chart.options.indexAxis === "y"
                        ? "horizontalBar"
                        : chart.config.type
                ),
                labels: chart.data.labels,
                data: chart.data.datasets.map((dataset) => dataset.data),
            }));
            """)

    def open_tab(self, label):
        self.click_and_wait_for_next_page(
            self.selenium.find_element(
                By.XPATH,
                f'//ul[contains(@class, "analytics-tabs")]//a[text()="{label}"]',
            )
        )

    def test_charts_render_account_names_as_text(self):
        name = "</script><b>Savings</b>"
        account = self.create_account(name=name, currency=self.currency)
        self.create_income(amount=Decimal("310"), account=account)
        self.create_expenditure(amount=Decimal("100"), account=account)

        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(
            f"{self.live_server_url}{reverse('analytics:list')}?tab=accounts"
        )

        heading = self.selenium.find_element(By.CSS_SELECTOR, "#chartContainer h2")
        self.assertEqual(heading.text, f"{name} - {self.currency.name}")
        self.assertEqual(self.find_now(heading, By.TAG_NAME, "b"), [])

        charts = sorted(
            (chart for chart in self.get_charts() if chart["id"]),
            key=lambda chart: chart["type"],
        )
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
        self.selenium.get(
            f"{self.live_server_url}{reverse('analytics:list')}?tab=accounts"
        )

        self.selenium.find_element(By.CSS_SELECTOR, "#chartContainer canvas")
        line_chart = next(
            chart for chart in self.get_charts() if chart["id"].startswith("lineChart")
        )
        balances = line_chart["data"][0]
        self.assertEqual(len(balances), 6)
        self.assertEqual(Decimal(balances[-1]), Decimal("0"))

    def test_overview_cards_and_spending_by_category(self):
        account = self.create_account(name="Wallet", currency=self.currency)
        food = self.create_category(name="Food", author=self.user)
        rent = self.create_category(name="Rent", author=self.user)
        self.create_income(amount=Decimal("2000"), account=account)
        self.create_expenditure(amount=Decimal("120"), account=account, category=food)
        self.create_expenditure(amount=Decimal("800"), account=account, category=rent)
        self.create_expenditure(amount=Decimal("30"), account=account)

        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('analytics:list')}")

        cards = self.selenium.find_elements(By.CSS_SELECTOR, "#overview .overview-card")
        self.assertEqual(
            [card.text.split("\n")[:2] for card in cards],
            [
                ["Income", "2,000.00 USD"],
                ["Expenditures", "950.00 USD"],
                ["Net", "1,050.00 USD"],
                ["Savings rate", "52.5%"],
            ],
        )

        self.open_tab("Spending")
        self.selenium.find_element(By.CSS_SELECTOR, "#overview .ranked-chart canvas")
        self.wait_for_charts()
        # A stale static bundle would still load Chart.js 2.
        self.assertTrue(
            self.selenium.execute_script("return Chart.version").startswith("4.")
        )
        category_chart = next(
            chart
            for chart in self.get_charts()
            if chart["type"] == "horizontalBar"
            and chart["labels"][-1] == "Uncategorised"
        )
        self.assertEqual(category_chart["labels"], ["Rent", "Food", "Uncategorised"])
        self.assertEqual(
            [Decimal(str(value)) for value in category_chart["data"][0]],
            [Decimal("800"), Decimal("120"), Decimal("30")],
        )

    def test_trends_tags_total_balance_and_largest_expenditures(self):
        wallet = self.create_account(name="Wallet", currency=self.currency)
        bank = self.create_account(name="Bank", currency=self.currency)
        food = self.create_category(name="Food", author=self.user)
        trip = self.create_tag(name="Trip", author=self.user)
        self.create_income(amount=Decimal("1000"), account=bank)
        self.create_income(amount=Decimal("200"), account=wallet)
        rent = self.create_expenditure(
            amount=Decimal("700"), account=bank, description="Rent"
        )
        self.create_expenditure(
            amount=Decimal("50"), account=wallet, category=food, tags=[trip]
        )

        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('analytics:list')}")

        self.open_tab("Spending")
        self.selenium.find_element(By.CSS_SELECTOR, "#overview .ranked-chart canvas")
        charts = self.get_charts()

        trends = next(
            chart
            for chart in charts
            if chart["type"] == "bar"
            and chart["labels"][0] != chart["labels"][-1]
            and len(chart["data"]) == 2
        )
        self.assertEqual(
            [Decimal(str(series[-1])) for series in trends["data"]],
            [Decimal("700"), Decimal("50")],
        )

        tag_chart = next(
            chart
            for chart in charts
            if chart["type"] == "horizontalBar" and chart["labels"] == ["Trip"]
        )
        self.assertEqual(Decimal(str(tag_chart["data"][0][0])), Decimal("50"))

        # Applying the filters stays on the current tab.
        self.click_and_wait_for_next_page(
            self.selenium.find_element(
                By.CSS_SELECTOR, '#filterForm button[type="submit"]'
            )
        )
        self.assertIn("tab=spending", self.selenium.current_url)

        self.open_tab("Accounts")
        self.selenium.find_element(
            By.CSS_SELECTOR, "#overview .total-balance-chart canvas"
        )
        total_balance = next(
            chart
            for chart in self.get_charts()
            if chart["id"] == "" and chart["type"] == "line"
        )
        self.assertEqual(Decimal(str(total_balance["data"][0][-1])), Decimal("450"))

        self.open_tab("Largest expenditures")
        rows = self.selenium.find_elements(
            By.CSS_SELECTOR, "#overview .largest-expenditures tbody tr"
        )
        self.assertEqual(len(rows), 2)
        self.assertIn("Rent", rows[0].text)
        self.assertIn("700.00 USD", rows[0].text)
        self.click_and_wait_for_next_page(rows[0].find_element(By.LINK_TEXT, "Rent"))
        self.assertTrue(self.selenium.current_url.endswith(rent.get_absolute_url()))

    def test_recurring_payments(self):
        account = self.create_account(name="Wallet", currency=self.currency)
        last = timezone.localdate() - timedelta(days=2)
        payments = [
            self.create_expenditure(
                amount=Decimal("9.99"),
                account=account,
                description="Music streaming",
                date=last - relativedelta(months=months),
            )
            for months in (3, 2, 1, 0)
        ]
        self.create_expenditure(
            amount=Decimal("42"), account=account, description="Shoes"
        )

        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('analytics:list')}")
        self.open_tab("Recurring")

        total = self.selenium.find_element(By.CSS_SELECTOR, ".recurring-total")
        self.assertIn("9.99 USD", total.text)
        rows = self.selenium.find_elements(By.CSS_SELECTOR, ".recurring-table tbody tr")
        self.assertEqual(len(rows), 1)
        self.assertIn("Music streaming", rows[0].text)
        self.assertIn("Monthly", rows[0].text)

        self.click_and_wait_for_next_page(
            rows[0].find_element(By.LINK_TEXT, "Music streaming")
        )
        self.assertTrue(
            self.selenium.current_url.endswith(payments[-1].get_absolute_url())
        )

    def test_describes_the_period_when_asked(self):
        self.user.settings.analytics_ai = True
        self.user.settings.save()
        self.account = self.create_account(currency=self.currency)
        self.create_expenditure(amount=Decimal("100"))

        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('analytics:list')}")
        result = self.selenium.find_element(By.ID, "summaryResult")
        note = self.selenium.find_element(By.ID, "summaryNote")
        self.assertEqual(result.text, "")
        self.assertFalse(note.is_displayed())

        self.selenium.find_element(By.CSS_SELECTOR, "#summaryForm button").click()

        # What the fake provider answers with.
        WebDriverWait(self.selenium, 10).until(lambda driver: result.text == "fake")
        self.assertTrue(note.is_displayed())

    def test_answers_questions_with_charts(self):
        self.user.settings.analytics_ai = True
        self.user.settings.save()
        self.account = self.create_account(currency=self.currency)
        for name, amount in (("<b>Books</b>", 100), ("Rent", 300)):
            self.create_expenditure(
                amount=Decimal(amount), category=self.create_category(name=name)
            )
        spending = {"title": "<i>Spending</i>", "measure": "spending"}
        provider = mock.Mock()
        provider.answer.return_value = json.dumps(
            {
                "queries": [
                    {**spending, "group_by": "category", "chart": "pie"},
                    {**spending, "group_by": "month", "split_by": "category"},
                    {**spending, "chart": "figure"},
                ],
                "cannot_answer": "",
            }
        )

        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('analytics:list')}")
        self.open_tab("Ask")

        with mock.patch.object(ask_services, "get_provider", return_value=provider):
            self.selenium.find_element(By.CSS_SELECTOR, "#askExamples button").click()
            WebDriverWait(self.selenium, 10).until(
                lambda driver: driver.find_elements(By.CSS_SELECTOR, ".ask-answer")
            )

        # What the fake provider writes.
        WebDriverWait(self.selenium, 10).until(
            lambda driver: driver.find_element(By.CSS_SELECTOR, ".ask-text").text
            == "fake"
        )
        answers = self.selenium.find_elements(By.CSS_SELECTOR, ".ask-answer")
        self.assertEqual(len(answers), 3)
        self.assertEqual(
            answers[0].find_element(By.TAG_NAME, "h2").text, "<i>Spending</i>"
        )
        types = self.selenium.execute_script(
            "return Object.values(Chart.instances).map((chart) => chart.config.type)"
        )
        self.assertEqual(types, ["pie", "bar"])
        self.assertIn("400.00 USD", answers[2].text)

        answers[0].find_element(By.TAG_NAME, "summary").click()
        rows = answers[0].find_elements(By.CSS_SELECTOR, "tbody tr")
        self.assertEqual(
            [row.text for row in rows], ["Rent 300.00 USD", "<b>Books</b> 100.00 USD"]
        )
