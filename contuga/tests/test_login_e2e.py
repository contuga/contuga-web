from django.contrib.staticfiles.testing import LiveServerTestCase
from selenium.webdriver.common.by import By

from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
    shared_browser,
)


# StaticLiveServerTestCase doesn't work as expected
# See https://github.com/jazzband/django-pipeline/issues/593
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
        self.user = self.create_user(email=self.user_email, password=self.user_password)

    def test_login(self):
        self.selenium.get(self.live_server_url)

        self.login_with_form()
        self.verify_login_is_complete()

    def test_logout(self):
        self.selenium.get(self.live_server_url)
        self.login_with_form()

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
