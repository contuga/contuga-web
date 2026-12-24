from unittest import mock

from django.contrib.staticfiles.testing import LiveServerTestCase
from django.core.cache import cache
from django.urls import reverse
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select, WebDriverWait

from contuga.contrib.etoro.tests.utils import EtoroMixin, FakeEtoro, closed
from contuga.contrib.etoro.tests.utils import position as etoro_position
from contuga.contrib.investments import constants
from contuga.contrib.investments.models import Instrument
from contuga.contrib.trading212.tests.utils import (
    FakeTrading212,
    Trading212Mixin,
    instrument,
    order,
    position,
)
from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
    shared_browser,
)


class InvestmentsTestCase(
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
        self.user.settings.base_currency = self.currency
        self.user.settings.save()
        self.account = self.create_account(name="Broker", currency=self.currency)
        self.create_connection()
        acme = instrument(currency="EUR")
        self.use(
            FakeTrading212(
                orders=[
                    order(
                        "f2",
                        "60",
                        side="SELL",
                        quantity="1",
                        price="60",
                        when="2026-11-20",
                        realised="10",
                        held=acme,
                    ),
                    order("f1", "100", held=acme),
                ],
                positions=[position(quantity="1", average="50", current="70")],
            )
        )

    def find(self, selector):
        return self.selenium.find_element(By.CSS_SELECTOR, selector)

    def open(self, name):
        self.selenium.get(f"{self.live_server_url}{reverse(name)}")

    def sync_and_link(self):
        self.open("trading212:detail")
        self.find("#sync").click()
        WebDriverWait(self.selenium, 10).until(
            lambda browser: browser.find_elements(By.CSS_SELECTOR, "#currencies")
        )
        self.click_and_wait_for_next_page(
            self.find(f"a[href$='{reverse('trading212:accounts')}']")
        )
        Select(self.find("[name=EUR]")).select_by_visible_text("Broker")
        self.click_and_wait_for_next_page(self.find("#accountsForm [type=submit]"))

    def test_fills_in_the_missing_sectors(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.sync_and_link()

        self.selenium.get(
            f"{self.live_server_url}{reverse('investments:analytics')}?tab=allocation"
        )
        self.click_and_wait_for_next_page(self.find("#missingSectors"))
        self.click_and_wait_for_next_page(self.find("#suggestSectors"))
        self.assertIsNone(Instrument.objects.get(owner=self.user).sector)
        self.assertEqual(
            Select(self.find("#sectorsForm select")).first_selected_option.text,
            "Energy",
        )

        self.click_and_wait_for_next_page(self.find("#sectorsForm [type=submit]"))
        self.assertIn("The sectors were saved.", self.find("body").text)
        self.assertEqual(
            Instrument.objects.get(owner=self.user).sector, constants.ENERGY
        )
        self.assertFalse(
            self.selenium.find_elements(By.CSS_SELECTOR, "#missingSectors")
        )

    def test_from_sync_to_analytics(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.sync_and_link()

        self.open("investments:list")
        self.click_and_wait_for_next_page(self.find("#portfolios h2 a"))
        self.assertIn("Acme", self.find("#holdings").text)
        self.assertIn("70.00", self.find("#holdings").text)

        self.click_and_wait_for_next_page(self.find("#holdings a"))
        self.click_and_wait_for_next_page(self.find("#suggestSector"))
        self.assertEqual(
            Select(self.find("#id_sector")).first_selected_option.text, "Energy"
        )
        self.click_and_wait_for_next_page(self.find("#instrumentForm [type=submit]"))
        self.assertIn("The instrument was saved.", self.find("body").text)
        self.assertEqual(
            Instrument.objects.get(owner=self.user).sector, constants.ENERGY
        )

        self.open("investments:analytics")
        self.assertIn("100.00 EUR", self.find("#tradeSummary").text)
        self.click_and_wait_for_next_page(
            self.selenium.find_element(By.LINK_TEXT, "Allocation")
        )
        self.assertTrue(
            self.selenium.execute_script(
                "return Boolean(Chart.getChart('valueBySectorChart'))"
            )
        )

        self.click_and_wait_for_next_page(
            self.selenium.find_element(By.LINK_TEXT, "Sales report")
        )
        row = self.find("#salesReport tbody tr").text
        self.assertIn("Acme", row)
        self.assertIn("60.00 EUR", row)
        self.assertIn("10.00", row)
        self.assertIn("export=csv", self.find("#exportReport").get_attribute("href"))

    def test_trades_are_booked_in_the_account(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.sync_and_link()

        self.selenium.get(f"{self.live_server_url}{reverse('transactions:list')}")

        text = self.find("body").text
        self.assertIn("Bought: Acme", text)
        self.assertIn("Sold: Acme", text)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, -40)


class ManualPortfolioTestCase(LiveServerTestCase, TestMixin, EndToEndTestMixin):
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
        self.account = self.create_account(name="Bonds EUR", currency=self.currency)

    def find(self, selector):
        return self.selenium.find_element(By.CSS_SELECTOR, selector)

    def fill(self, selector, value):
        field = self.find(selector)
        field.clear()
        field.send_keys(value)

    def test_buy_and_sell_by_hand(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('investments:list')}")
        self.click_and_wait_for_next_page(self.find("#addPortfolio"))

        self.fill("#id_name", "Bonds")
        Select(self.find("#id_currency")).select_by_visible_text("Euro")
        Select(self.find("#id_accounts")).select_by_visible_text("Bonds EUR")
        self.click_and_wait_for_next_page(self.find("#portfolioForm [type=submit]"))

        self.click_and_wait_for_next_page(self.find("#addTrade"))
        self.find("#tradeForm details summary").click()
        self.fill("#id_ticker", "BG2035")
        self.fill("#id_name", "Bulgaria 2035")
        self.fill("#id_currency_code", "EUR")
        self.fill("#id_quantity", "10")
        self.fill("#id_price", "100")
        self.click_and_wait_for_next_page(self.find("#tradeForm [type=submit]"))
        self.assertIn("Bulgaria 2035", self.find("#holdings").text)
        self.assertIn("-1,000.00", self.find("#portfolioAccounts").text)

        self.click_and_wait_for_next_page(self.find("#holdings .sell"))
        self.assertEqual(self.find("#id_quantity").get_attribute("value"), "10")
        self.fill("#id_price", "105")
        self.click_and_wait_for_next_page(self.find("#tradeForm [type=submit]"))

        self.assertIn("Nothing held.", self.find("body").text)
        self.assertIn("50.00", self.find("#portfolioAccounts").text)
        self.assertIn("50.00", self.find("#results").text)


class EtoroTestCase(LiveServerTestCase, TestMixin, EndToEndTestMixin, EtoroMixin):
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
        self.dollar = self.create_currency(name="Dollar", code="USD")
        self.account = self.create_account(name="eToro cash", currency=self.dollar)
        self.use(
            FakeEtoro(
                positions=[etoro_position(units="2", amount="100", pnl="20")],
                history=[closed(8001, investment="200", profit="30", fees="-4")],
            )
        )

    def find(self, selector):
        return self.selenium.find_element(By.CSS_SELECTOR, selector)

    def test_connect_sync_and_book(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.selenium.get(f"{self.live_server_url}{reverse('etoro:detail')}")

        self.find("#id_api_key").send_keys("public-key")
        self.find("#id_user_key").send_keys("user-key")
        with mock.patch(
            "contuga.contrib.etoro.client.Client.account", return_value="4242"
        ):
            self.click_and_wait_for_next_page(self.find("#connectForm [type=submit]"))
        self.assertIn("The keys were verified and saved.", self.find("body").text)

        self.find("#sync").click()
        WebDriverWait(self.selenium, 10).until(
            lambda browser: browser.find_elements(By.CSS_SELECTOR, "#snapshot")
        )
        self.assertIn("170.00 USD", self.find("#snapshot").text)

        self.click_and_wait_for_next_page(
            self.find(f"a[href$='{reverse('etoro:account')}']")
        )
        Select(self.find("#id_account")).select_by_visible_text("eToro cash")
        self.click_and_wait_for_next_page(self.find("#accountForm [type=submit]"))
        self.assertIn("eToro cash", self.find("#account").text)

        self.click_and_wait_for_next_page(
            self.selenium.find_element(By.LINK_TEXT, "Open the portfolio")
        )
        self.assertIn("Acme Inc", self.find("#holdings").text)

        self.selenium.get(f"{self.live_server_url}{reverse('transactions:list')}")
        text = self.find("body").text
        self.assertIn("Bought: Acme Inc", text)
        self.assertIn("Sold: Acme Inc", text)
        self.assertIn("Dividend: Acme Inc", text)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, -66)
