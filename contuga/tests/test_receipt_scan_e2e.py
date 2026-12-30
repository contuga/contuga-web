import os
import shutil
import tempfile
from decimal import Decimal
from unittest import mock

from django.contrib.staticfiles.testing import LiveServerTestCase
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions
from selenium.webdriver.support.ui import Select, WebDriverWait

from contuga.contrib.ai import constants as ai_constants
from contuga.contrib.ai.providers import base as provider_base
from contuga.contrib.categories import constants as category_constants
from contuga.contrib.receipts.extractors import fake
from contuga.contrib.receipts.models import AIProviderCredential
from contuga.contrib.receipts.tests.helpers import (
    RECEIPT_TEXT,
    PrivateMediaMixin,
    make_image_bytes,
)
from contuga.contrib.transactions import constants as transaction_constants
from contuga.contrib.transactions.models import Transaction
from contuga.mixins import TestMixin
from contuga.tests.mixins.e2e_test_mixin import (
    EndToEndTestMixin,
    SingleThreadedLiveServerThread,
    shared_browser,
)
from contuga.tests.mixins.transaction_form_page_mixin import TransactionFormPageMixin

# The test settings use the fake extractor (RECEIPT_EXTRACTOR_OVERRIDE = "fake").
# The suggestion combines the merchant and the description.
EXPECTED_DESCRIPTION = f"{fake.FAKE_MERCHANT} - {fake.FAKE_DESCRIPTION}"


class SeleniumTestCase(
    PrivateMediaMixin,
    LiveServerTestCase,
    TestMixin,
    EndToEndTestMixin,
    TransactionFormPageMixin,
):
    server_thread_class = SingleThreadedLiveServerThread

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.selenium = shared_browser()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.selenium.delete_all_cookies()

        self.user_email = "john.doe@example.com"
        self.user_password = "password"
        self.user = self.create_user(email=self.user_email, password=self.user_password)

        self.currency = self.create_currency()
        self.account = self.create_account()
        self.category = self.create_category(
            transaction_type=category_constants.EXPENDITURE
        )

        AIProviderCredential.objects.create(
            user=self.user, provider=ai_constants.CLAUDE
        )
        user_settings = self.user.settings
        user_settings.receipt_provider = ai_constants.CLAUDE
        user_settings.default_account = self.account
        user_settings.default_expenditures_category = self.category
        user_settings.save()

        directory = tempfile.mkdtemp(prefix="receipt_e2e_")
        self.image_path = os.path.join(directory, "receipt.jpg")
        with open(self.image_path, "wb") as image_file:
            image_file.write(make_image_bytes(size=(200, 300)))
        self.text_path = os.path.join(directory, "receipt.txt")
        with open(self.text_path, "wb") as text_file:
            text_file.write(RECEIPT_TEXT.encode("cp1251"))
        self.addCleanup(shutil.rmtree, directory, ignore_errors=True)

    def test_scan_receipt_adds_tags_and_saves_them(self):
        # The fake extractor suggests the merchant and the user's first tag.
        existing_tag = self.create_tag(name="household")

        self.selenium.get(self.live_server_url)
        self.login()
        self.navigate_to_transaction_create_page()

        form = self.selenium.find_element(By.XPATH, "//main/div/div/form")
        form.find_element(By.NAME, "receipt").send_keys(self.image_path)

        def chip_names(driver):
            chips = form.find_elements(By.CSS_SELECTOR, "tag")
            return sorted(chip.get_attribute("title") for chip in chips)

        expected = sorted([fake.FAKE_MERCHANT, existing_tag.name])
        WebDriverWait(self.selenium, 10).until(
            lambda driver: chip_names(driver) == expected
        )

        # The success note mentions the tags, and nothing was submitted yet.
        messages = form.find_element(By.CSS_SELECTOR, "[data-receipt-scan-messages]")
        self.assertIn("Tags were added from the receipt.", messages.text)
        self.assertEqual(Transaction.objects.count(), 0)

        self.submit_transaction_form()

        transaction = Transaction.objects.get()
        self.assertEqual(
            sorted(transaction.tags.values_list("name", flat=True)), expected
        )

    def test_scan_receipt_keeps_the_tags_already_entered(self):
        self.create_tag(name="household")

        self.selenium.get(self.live_server_url)
        self.login()
        self.navigate_to_transaction_create_page()

        form = self.selenium.find_element(By.XPATH, "//main/div/div/form")
        tags_input = form.find_element(By.CLASS_NAME, "tagify__input")
        tags_input.send_keys("personal", Keys.ENTER)
        WebDriverWait(self.selenium, 5).until(
            lambda driver: form.find_elements(By.CSS_SELECTOR, 'tag[title="personal"]')
        )

        form.find_element(By.NAME, "receipt").send_keys(self.image_path)

        def chip_names(driver):
            chips = form.find_elements(By.CSS_SELECTOR, "tag")
            return sorted(chip.get_attribute("title") for chip in chips)

        WebDriverWait(self.selenium, 10).until(
            lambda driver: chip_names(driver)
            == sorted(["personal", fake.FAKE_MERCHANT, "household"])
        )

    def test_scan_receipt_fills_form_and_saves(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.navigate_to_transaction_create_page()

        form = self.selenium.find_element(By.XPATH, "//main/div/div/form")
        form.find_element(By.CSS_SELECTOR, "[data-receipt-scan-button]")

        form.find_element(By.NAME, "receipt").send_keys(self.image_path)

        amount_input = form.find_element(By.NAME, "amount")
        WebDriverWait(self.selenium, 10).until(
            lambda driver: amount_input.get_attribute("value") == str(fake.FAKE_TOTAL)
        )

        description_input = form.find_element(By.NAME, "description")
        self.assertEqual(description_input.get_attribute("value"), EXPECTED_DESCRIPTION)

        type_input = Select(form.find_element(By.NAME, "type"))
        self.verify_transaction_type_input(
            type_input, transaction_constants.EXPENDITURE
        )

        category_input = Select(form.find_element(By.NAME, "category"))
        selected_category = category_input.first_selected_option.get_attribute("value")
        self.assertTrue(selected_category)

        # The filled fields are highlighted and the form is not submitted.
        self.assertIn("bg-warning-subtle", amount_input.get_attribute("class"))
        self.assertEqual(Transaction.objects.count(), 0)

        self.submit_transaction_form()

        transaction = Transaction.objects.get()
        self.assertEqual(transaction.amount, Decimal(str(fake.FAKE_TOTAL)))
        self.assertEqual(transaction.description, EXPECTED_DESCRIPTION)
        self.assertEqual(transaction.account, self.account)
        self.assertEqual(str(transaction.category.pk), selected_category)
        self.assertTrue(transaction.receipt)

        WebDriverWait(self.selenium, 5).until(
            expected_conditions.presence_of_element_located(
                (By.CSS_SELECTOR, "img.img-thumbnail")
            )
        )

    def scan_and_open_details(self):
        form = self.selenium.find_element(By.XPATH, "//main/div/div/form")
        form.find_element(By.NAME, "receipt").send_keys(self.image_path)
        alert = form.find_element(By.CSS_SELECTOR, ".alert-danger")
        closed_text = alert.text
        alert.find_element(By.TAG_NAME, "summary").click()
        return closed_text, alert.text

    def test_failed_scan_explains_why_in_the_details(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.navigate_to_transaction_create_page()

        error = provider_base.rate_limited_error().with_status(429)
        with mock.patch.object(fake.FakeExtractor, "extract", side_effect=error):
            closed_text, open_text = self.scan_and_open_details()

        self.assertIn(str(error), closed_text)
        self.assertNotIn(error.hint, closed_text)
        self.assertIn(error.hint, open_text)
        self.assertIn("HTTP status: 429", open_text)

    def test_scan_after_the_session_expired_says_so(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.navigate_to_transaction_create_page()
        self.selenium.delete_cookie("sessionid")

        _closed_text, open_text = self.scan_and_open_details()

        self.assertIn("Your session may have expired.", open_text)

    def test_scan_text_receipt_fills_form_and_saves(self):
        self.selenium.get(self.live_server_url)
        self.login()
        self.navigate_to_transaction_create_page()

        form = self.selenium.find_element(By.XPATH, "//main/div/div/form")
        file_input = form.find_element(By.NAME, "receipt")
        self.assertEqual(
            file_input.get_attribute("accept"), "image/*,application/pdf,text/plain"
        )
        file_input.send_keys(self.text_path)

        amount_input = form.find_element(By.NAME, "amount")
        WebDriverWait(self.selenium, 10).until(
            lambda driver: amount_input.get_attribute("value") == str(fake.FAKE_TOTAL)
        )
        self.assertEqual(Transaction.objects.count(), 0)

        self.submit_transaction_form()

        transaction = Transaction.objects.get()
        self.assertEqual(transaction.amount, Decimal(str(fake.FAKE_TOTAL)))
        self.assertTrue(transaction.receipt.name.endswith(".txt"))
        self.assertEqual(transaction.receipt_kind, "text")
        with transaction.receipt.open("rb") as stored:
            self.assertEqual(stored.read().decode("utf-8"), RECEIPT_TEXT.strip())

        # The detail page links to the file instead of showing a thumbnail.
        WebDriverWait(self.selenium, 5).until(
            expected_conditions.presence_of_element_located(
                (By.CSS_SELECTOR, "a.receipt-download .fa-file-text-o")
            )
        )
        self.assertFalse(
            self.find_now(self.selenium, By.CSS_SELECTOR, "img.img-thumbnail")
        )

    def test_scan_receipt_learns_the_chosen_category(self):
        # The fake extractor suggests the first category by name, which is
        # one of the defaults every new user gets.
        learned = self.create_category(
            name="Restaurants", transaction_type=category_constants.EXPENDITURE
        )

        self.selenium.get(self.live_server_url)
        self.login()

        def scan(form):
            form.find_element(By.NAME, "receipt").send_keys(self.image_path)
            amount_input = form.find_element(By.NAME, "amount")
            WebDriverWait(self.selenium, 10).until(
                lambda driver: amount_input.get_attribute("value")
                == str(fake.FAKE_TOTAL)
            )
            return Select(form.find_element(By.NAME, "category"))

        self.navigate_to_transaction_create_page()
        form = self.selenium.find_element(By.XPATH, "//main/div/div/form")
        category_input = scan(form)
        self.assertNotEqual(
            category_input.first_selected_option.get_attribute("value"),
            str(learned.pk),
        )
        category_input.select_by_value(str(learned.pk))
        self.submit_transaction_form()
        WebDriverWait(self.selenium, 5).until(
            lambda driver: Transaction.objects.count() == 1
        )

        self.navigate_to_transaction_create_page()
        form = self.selenium.find_element(By.XPATH, "//main/div/div/form")
        category_input = scan(form)
        self.assertEqual(
            category_input.first_selected_option.get_attribute("value"),
            str(learned.pk),
        )
