from django.contrib.staticfiles.testing import LiveServerTestCase
from django.urls import reverse
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions
from selenium.webdriver.support.wait import WebDriverWait

from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
    shared_browser,
)

LINE_COLOR = """
const chart = Chart.getChart(document.querySelector('.net-worth-sparkline canvas'));
return chart.getDatasetMeta(0).dataset.options.borderColor;
"""

# Read from the options the chart was drawn with, as Chart.js copies some of the
# defaults when it creates a chart.
CHART_COLORS = """
const chart = Chart.getChart(document.querySelector('.ranked-chart canvas'));
const scale = chart.scales.x;
return [
  scale.options.setContext(scale.getContext(0)).ticks.color,
  scale.options.setContext(scale.getContext(0)).grid.color,
];
"""


class ThemeTestCase(LiveServerTestCase, TestMixin, EndToEndTestMixin):
    server_thread_class = SingleThreadedLiveServerThread

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.selenium = shared_browser()

    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        euro = self.create_currency(name="Euro", code="EUR")
        self.user.settings.base_currency = euro
        self.user.settings.save()
        self.account = self.create_account(currency=euro)
        self.create_income()
        self.selenium.get(f"{self.live_server_url}{reverse('pages:home')}")
        # The browser is shared with the other tests, and so is what it saves.
        self.addCleanup(self.selenium.execute_script, "localStorage.clear()")

    def theme(self):
        return self.selenium.execute_script(
            "return document.documentElement.getAttribute('data-bs-theme')"
        )

    def switch_to(self, theme):
        button = WebDriverWait(self.selenium, 5).until(
            expected_conditions.element_to_be_clickable(
                (By.CSS_SELECTOR, f"button[data-theme={theme}]")
            )
        )
        button.click()
        self.assertEqual(button.get_attribute("aria-pressed"), "true")

    def test_visitors_switch_in_the_footer(self):
        self.switch_to("dark")
        self.assertEqual(self.theme(), "dark")

        self.selenium.refresh()
        self.assertEqual(self.theme(), "dark")

        self.switch_to("light")
        self.assertEqual(self.theme(), "light")

    def test_the_system_decides_until_a_mode_is_chosen(self):
        system = self.selenium.execute_script(
            "return matchMedia('(prefers-color-scheme: dark)').matches"
        )
        expected = "dark" if system else "light"
        self.assertEqual(self.theme(), expected)

        self.switch_to("light" if system else "dark")
        self.assertNotEqual(self.theme(), expected)

        self.switch_to("system")
        self.assertEqual(self.theme(), expected)

    def test_users_switch_in_their_menu_and_charts_follow(self):
        self.login()

        colors = []
        for theme in ("light", "dark"):
            self.selenium.find_element(By.CLASS_NAME, "user-toggle").click()
            self.switch_to(theme)
            self.assertEqual(self.theme(), theme)
            colors.append(self.selenium.execute_script(LINE_COLOR))

        self.assertEqual(colors, ["#2c5aa0", "#7aa7e6"])

    def test_chart_labels_and_grid_follow(self):
        self.create_expenditure()
        self.login()
        self.selenium.get(
            f"{self.live_server_url}{reverse('analytics:list')}?tab=spending"
        )

        colors = {}
        for theme in ("dark", "light"):
            self.selenium.find_element(By.CLASS_NAME, "user-toggle").click()
            self.switch_to(theme)
            colors[theme] = self.selenium.execute_script(CHART_COLORS)

        self.assertEqual(
            colors, {"dark": ["#9aa6b4", "#2b333e"], "light": ["#5f6b7a", "#eceff3"]}
        )
