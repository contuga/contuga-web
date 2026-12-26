import atexit
import signal
import sys
from multiprocessing.util import Finalize

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.servers.basehttp import WSGIServer
from django.shortcuts import resolve_url
from django.test import Client
from django.test.testcases import LiveServerThread, QuietWSGIRequestHandler
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions
from selenium.webdriver.support.wait import WebDriverWait

UserModel = get_user_model()


_browser = None
_default_window_size = None


def shared_browser():
    """One Firefox for the whole test run. Starting one for every test class
    cost a few seconds each and threw away its cache. Each class gets it
    without cookies and at the default window size, so state from the
    previous class doesn't carry over."""
    global _browser, _default_window_size

    if _browser is None:
        _browser = WebDriver()
        _browser.implicitly_wait(EndToEndTestMixin.implicit_wait)
        _default_window_size = _browser.get_window_size()
        atexit.register(_quit_browser)
        # Parallel test workers end with os._exit(), which skips atexit, so
        # without these each parallel run left a Firefox per worker running.
        # multiprocessing runs its finalizers as a worker exits; SIGTERM
        # covers a run that's stopped.
        Finalize(None, _quit_browser, exitpriority=10)
        signal.signal(signal.SIGTERM, _quit_browser_and_exit)
    else:
        if _browser.current_url.startswith("http"):
            _browser.delete_all_cookies()
        _browser.set_window_size(
            _default_window_size["width"], _default_window_size["height"]
        )

    return _browser


def _quit_browser():
    global _browser

    if _browser is not None:
        _browser.quit()
        _browser = None


def _quit_browser_and_exit(signum, frame):
    _quit_browser()
    sys.exit(128 + signum)


class SingleThreadedLiveServerThread(LiveServerThread):
    # With in-memory SQLite every server thread shares one connection, which
    # isn't thread-safe. Overlapping requests (e.g. aborted tag autocomplete
    # fetches) could read an empty session and make Django delete the session
    # cookie, logging the browser out mid-test.
    def _create_server(self, connections_override=None):
        return WSGIServer(
            (self.host, self.port),
            QuietWSGIRequestHandler,
            allow_reuse_address=False,
        )


class EndToEndTestMixin:
    # Matches the implicitly_wait the test classes set up.
    implicit_wait = 10

    def find_now(self, parent, by, value):
        """find_elements without the implicit wait. When nothing matches,
        find_elements waits the whole implicit wait first, so checks that
        something is absent took ten seconds each."""
        self.selenium.implicitly_wait(0)
        try:
            return parent.find_elements(by, value)
        finally:
            self.selenium.implicitly_wait(self.implicit_wait)

    def login(self):
        """Log in with a session cookie and open the page the login form
        redirects to. Faster than the form, which test_login_e2e covers.
        The browser has to be on the live server already."""
        client = Client()
        client.force_login(self.user)
        self.selenium.add_cookie(
            {
                "name": settings.SESSION_COOKIE_NAME,
                "value": client.cookies[settings.SESSION_COOKIE_NAME].value,
                "path": "/",
            }
        )
        self.selenium.get(
            f"{self.live_server_url}{resolve_url(settings.LOGIN_REDIRECT_URL)}"
        )

    def login_with_form(self):
        self.navigate_to_login_form()
        self.fill_login_form(self.user_email, self.user_password)
        self.submit_login_form()

    def navigate_to_login_form(self):
        current_url = self.selenium.current_url

        link = self.selenium.find_element(By.LINK_TEXT, "Login")
        link.click()

        WebDriverWait(self.selenium, 5).until(
            expected_conditions.url_changes(current_url)
        )

    def fill_login_form(self, email, password):
        # The username is an email
        email_input = self.selenium.find_element(By.NAME, "username")
        email_input.send_keys(email)

        password_input = self.selenium.find_element(By.NAME, "password")
        password_input.send_keys(password)

    def submit_login_form(self):
        current_url = self.selenium.current_url

        button = self.selenium.find_element(
            By.XPATH, '//button[contains(text(), "Login")]'
        )
        button.click()

        WebDriverWait(self.selenium, 5).until(
            expected_conditions.url_changes(current_url)
        )

    def click_and_wait_for_next_page(self, element):
        # The old page often has the same elements (h1, body) as the next one,
        # so reading right after the click can see the old page.
        element.click()
        WebDriverWait(self.selenium, 10).until(
            expected_conditions.staleness_of(element)
        )

    def wait_for_scripts(self):
        """The page's scripts start in jQuery's ready callbacks, which can run
        just after the page has loaded. They're called in order, so this one
        comes last."""
        self.selenium.execute_async_script("jQuery(() => arguments[0]())")

    def go_back(self):
        current_url = self.selenium.current_url
        self.selenium.back()

        WebDriverWait(self.selenium, 5).until(
            expected_conditions.url_changes(current_url)
        )
