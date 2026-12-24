from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from contuga.contrib.imports.models import ImportBatch
from contuga.mixins import TestMixin

from ..client import InvalidCredentials, RateLimited, Trading212Error
from ..models import Connection
from .utils import FakeTrading212, Trading212Mixin, item

ACCOUNT = "contuga.contrib.trading212.client.Client.account"


class Trading212ViewTestCase(TestCase, TestMixin, Trading212Mixin):
    def setUp(self):
        cache.clear()
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Broker")
        self.client.force_login(self.user)

    def sync(self):
        data = {"start": 1}
        for _request in range(20):
            response = self.client.post(reverse("trading212:sync"), data).json()
            if response["done"]:
                return response
            data = {}

    def test_pages_require_login(self):
        self.client.logout()
        for name in ("detail", "connect", "accounts", "disconnect"):
            with self.subTest(name):
                response = self.client.get(reverse(f"trading212:{name}"))
                self.assertIn("/login/", response["Location"])

    def test_without_a_connection_asks_for_the_keys(self):
        response = self.client.get(reverse("trading212:detail"))

        self.assertRedirects(response, reverse("trading212:connect"))

    def test_connect(self):
        with mock.patch(ACCOUNT, return_value=("7", "EUR")):
            response = self.client.post(
                reverse("trading212:connect"),
                {"key_id": "key-id", "secret": "very-secret"},
                follow=True,
            )

        self.assertRedirects(response, reverse("trading212:detail"))
        self.assertContains(response, "The API key was verified and saved.")
        self.assertNotContains(response, "very-secret")
        self.assertEqual(Connection.objects.get().user, self.user)

    def test_a_rejected_key(self):
        with mock.patch(ACCOUNT, side_effect=InvalidCredentials("Not accepted.")):
            response = self.client.post(
                reverse("trading212:connect"),
                {"key_id": "key-id", "secret": "very-secret"},
            )

        self.assertContains(response, "Not accepted.")
        self.assertNotContains(response, "very-secret")
        self.assertFalse(Connection.objects.exists())

    def test_a_key_for_another_account(self):
        self.create_connection()

        with mock.patch(ACCOUNT, return_value=("8", "EUR")):
            response = self.client.post(
                reverse("trading212:connect"),
                {"key_id": "key-id", "secret": "very-secret"},
            )

        self.assertContains(response, "This key is for another Trading 212 account.")
        self.assertEqual(Connection.objects.get().external_id, "7")

    def test_connecting_is_rate_limited(self):
        with (
            self.settings(TRADING212_CONNECT_RATE_LIMIT=(1, 3600)),
            mock.patch(
                ACCOUNT, side_effect=InvalidCredentials("Not accepted.")
            ) as account,
        ):
            for _attempt in range(2):
                response = self.client.post(
                    reverse("trading212:connect"), {"key_id": "a", "secret": "b"}
                )

        self.assertContains(response, "Too many requests.")
        self.assertEqual(account.call_count, 1)

    def test_sync_choose_accounts_and_preview(self):
        self.create_connection()
        self.use(FakeTrading212([item("t1", "20"), item("t2", "5", currency="USD")]))

        self.assertEqual(self.sync(), {"done": True, "wait": 0, "count": 2})
        response = self.client.get(reverse("trading212:detail"))
        self.assertContains(response, "1,200.50 EUR")
        self.assertNotContains(response, 'id="drafts"')

        response = self.client.post(
            reverse("trading212:accounts"), {"EUR": self.account.pk}, follow=True
        )
        self.assertContains(response, "Trading 212 EUR → Broker")

        batch = ImportBatch.objects.get()
        response = self.client.get(batch.get_absolute_url())
        self.assertContains(response, "Trading 212 deposit")
        self.assertNotContains(response, "Change the columns")
        self.assertNotContains(response, "None")
        mapping = reverse("imports:mapping", args=[batch.pk])
        self.assertEqual(self.client.get(mapping).status_code, 404)

    def test_accounts_in_other_currencies_or_of_others_are_refused(self):
        self.create_connection()
        self.use(FakeTrading212([item("t1", "20")]))
        self.sync()
        dollars = self.create_account(
            name="Dollars", currency=self.create_currency(name="Dollar", code="USD")
        )
        other = self.create_user(email="jane@example.com")
        euro = self.create_currency(name="Euro", code="EUR", author=other)
        theirs = self.create_account(name="Theirs", owner=other, currency=euro)

        for account in (dollars, theirs):
            with self.subTest(account.name):
                response = self.client.post(
                    reverse("trading212:accounts"), {"EUR": account.pk}
                )
                self.assertEqual(response.status_code, 200)
        self.assertFalse(ImportBatch.objects.exists())

    def test_sync_errors(self):
        self.create_connection()
        fake = self.use(FakeTrading212())
        url = reverse("trading212:sync")
        self.client.post(url, {"start": 1})

        fake.error = RateLimited("slow down", 12)
        response = self.client.post(url)
        self.assertEqual(response.json(), {"done": False, "wait": 12, "count": 0})

        fake.error = Trading212Error("It's down.")
        response = self.client.post(url)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json(), {"error": "It's down."})

    def test_disconnect(self):
        self.create_connection()

        self.client.post(reverse("trading212:disconnect"))

        self.assertFalse(Connection.objects.exists())

    def test_settings_link_here(self):
        url = reverse("settings:detail")
        self.assertContains(self.client.get(url), "Connect</a>")

        self.create_connection()

        self.assertContains(self.client.get(url), "Open</a>")

    def test_new_accounts_can_be_created_for_each_currency(self):
        self.create_connection()
        self.use(FakeTrading212([item("t1", "20"), item("t2", "5", currency="USD")]))
        self.sync()

        response = self.client.get(reverse("trading212:accounts"))
        self.assertContains(response, "Create a new account: Trading 212 USD")
        self.client.post(
            reverse("trading212:accounts"), {"EUR": self.account.pk, "USD": "new"}
        )

        created = self.user.accounts.get(name="Trading 212 USD")
        self.assertEqual(created.currency.code, "USD")
        self.assertEqual(created.currency.author, self.user)
        connection = Connection.objects.get()
        self.assertEqual(
            {
                linked.currency_code: linked.account
                for linked in connection.linked_accounts.all()
            },
            {"EUR": self.account, "USD": created},
        )
        self.assertEqual(created.portfolio, connection.portfolio)
