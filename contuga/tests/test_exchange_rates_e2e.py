from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.staticfiles.testing import LiveServerTestCase
from django.urls import reverse
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.wait import WebDriverWait

from contuga.contrib.currencies.tests.test_bnb import EURO_CSV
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
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.dollar = self.create_currency(name="US Dollar", code="USD")
        self.user.settings.base_currency = self.euro
        self.user.settings.save()

    def test_a_rate_gives_totals_across_currencies(self):
        euro_account = self.create_account(name="Euro", currency=self.euro)
        dollar_account = self.create_account(name="Dollar", currency=self.dollar)
        self.create_income(amount=Decimal("1000"), account=euro_account)
        self.create_expenditure(amount=Decimal("200"), account=dollar_account)

        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('analytics:list')}")
        warning = self.selenium.find_element(By.CSS_SELECTOR, ".missing-rates")
        self.assertIn("USD", warning.text)

        self.click_and_wait_for_next_page(
            warning.find_element(By.LINK_TEXT, "Exchange rates")
        )
        self.create_exchange_rate(
            from_currency=self.dollar,
            to_currency=self.euro,
            rate=Decimal("0.5"),
        )
        self.selenium.refresh()
        self.assertIn(
            "1 USD = 0.5 EUR",
            self.selenium.find_element(By.ID, "exchangeRates").text,
        )

        self.selenium.get(f"{self.live_server_url}{reverse('analytics:list')}")
        cards = self.selenium.find_elements(
            By.CSS_SELECTOR, ".overview-converted .overview-card"
        )
        self.assertEqual(
            [card.text.split("\n")[:2] for card in cards],
            [
                ["Income", "1,000.00 EUR"],
                ["Expenditures", "100.00 EUR"],
                ["Net", "900.00 EUR"],
                ["Savings rate", "90.0%"],
                ["Net worth", "900.00 EUR"],
            ],
        )
        self.assertEqual(
            self.find_now(self.selenium, By.CSS_SELECTOR, ".missing-rates"), []
        )

        net_worth = WebDriverWait(self.selenium, 10).until(
            lambda driver: driver.execute_script("""
                const canvas = document.querySelector('.net-worth-chart canvas');
                const chart = window.Chart && Chart.getChart(canvas);
                return chart && chart.data.datasets[0].data;
                """)
        )
        self.assertEqual(len(net_worth), 6)
        self.assertEqual(net_worth[-1], 900)

    @mock.patch("contuga.contrib.currencies.bnb.download", return_value=EURO_CSV)
    def test_update_rates_from_bnb(self, download):
        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('currencies:rates')}")

        self.click_and_wait_for_next_page(
            self.selenium.find_element(By.CSS_SELECTOR, "#fetchRatesForm button")
        )

        body = self.selenium.find_element(By.TAG_NAME, "body").text
        self.assertIn("Saved 5 exchange rates for 12/08/2026.", body)
        self.assertIn(
            "1 USD = 0.921999 EUR",
            self.selenium.find_element(By.ID, "exchangeRates").text,
        )

    def test_chart_compares_currencies(self):
        pound = self.create_currency(name="Pound", code="GBP")
        for currency, day, rate in (
            (self.dollar, 1, "0.8"),
            (self.dollar, 2, "1"),
            (pound, 1, "1.2"),
            (pound, 2, "1.2"),
        ):
            self.create_exchange_rate(
                from_currency=currency,
                to_currency=self.euro,
                rate=Decimal(rate),
                date=date(2026, 6, day),
            )

        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(
            f"{self.live_server_url}{reverse('currencies:rate-chart')}"
            f"?base_currency={self.euro.pk}&currencies={self.dollar.pk}"
            f"&currencies={pound.pk}&start_date=2026-06-01&end_date=2026-06-30"
        )

        lines = """
            return Chart.getChart('rateChart').data.datasets.map((line) => [
                line.label,
                line.data.map((point) => Math.round(point.y * 100) / 100),
            ]);
            """
        self.assertCountEqual(
            self.selenium.execute_script(lines),
            [["USD", [0, 25]], ["GBP", [0, 0]]],
        )

        toggle = self.selenium.find_element(By.ID, "currenciesToggle")
        self.assertEqual(toggle.text, "Pound (GBP), US Dollar (USD)")
        toggle.click()
        search = self.selenium.find_element(
            By.CSS_SELECTOR, "#currencyPicker [type=search]"
        )
        search.send_keys("POU" + Keys.ENTER)
        self.assertEqual(
            [
                option.text
                for option in self.selenium.find_elements(
                    By.CSS_SELECTOR, "#currencyPicker .form-check"
                )
                if option.is_displayed()
            ],
            ["Pound (GBP)"],
        )

        # On its own a currency shows its rate.
        self.selenium.find_element(
            By.CSS_SELECTOR, f'#rateChartForm input[value="{pound.pk}"]'
        ).click()
        self.assertEqual(toggle.text, "US Dollar (USD)")
        search.send_keys(Keys.ESCAPE)
        self.click_and_wait_for_next_page(
            self.selenium.find_element(
                By.CSS_SELECTOR, "#rateChartForm button[type=submit]"
            )
        )
        self.assertEqual(self.selenium.execute_script(lines), [["USD", [0.8, 1]]])
