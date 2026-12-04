from django.contrib.staticfiles.testing import LiveServerTestCase
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.webdriver import WebDriver

from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
)


# StaticLiveServerTestCase doesn't work as expected
# See https://github.com/jazzband/django-pipeline/issues/593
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
        self.user = self.create_user(email=self.user_email, password=self.user_password)

    def test_login(self):
        self.selenium.get(self.live_server_url)

        self.login()
        self.verify_login_is_complete()

    def test_logout(self):
        self.selenium.get(self.live_server_url)
        self.login()

        self.selenium.find_element(By.LINK_TEXT, self.user.email).click()
        self.selenium.find_element(
            By.XPATH, "//*[normalize-space(text())='Logout']"
        ).click()

        self.assertTrue(
            self.selenium.find_element(By.LINK_TEXT, "Login").is_displayed()
        )

    def verify_login_is_complete(self):
        link = self.selenium.find_element(By.LINK_TEXT, self.user.email)

        self.assertTrue(link.is_displayed())
