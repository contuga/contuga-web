from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from contuga.contrib.investments.models import Portfolio
from contuga.mixins import TestMixin

from ..client import EtoroError, InvalidCredentials, RateLimited
from ..models import Connection
from .utils import EtoroMixin, FakeEtoro, closed, position

ACCOUNT = "contuga.contrib.etoro.client.Client.account"


class EtoroViewTestCase(TestCase, TestMixin, EtoroMixin):
    def setUp(self):
        cache.clear()
        self.user = self.create_user()
        self.dollar = self.create_currency(name="Dollar", code="USD")
        self.account = self.create_account(name="eToro cash", currency=self.dollar)
        self.client.force_login(self.user)

    def sync(self):
        data = {"start": 1}
        for _request in range(20):
            response = self.client.post(reverse("etoro:sync"), data).json()
            if response["done"]:
                return response
            data = {}

    def test_pages_require_login(self):
        self.client.logout()
        for name in ("detail", "connect", "account", "disconnect"):
            with self.subTest(name):
                response = self.client.get(reverse(f"etoro:{name}"))
                self.assertIn("/login/", response["Location"])

    def test_without_a_connection_asks_for_the_keys(self):
        response = self.client.get(reverse("etoro:detail"))

        self.assertRedirects(response, reverse("etoro:connect"))

    def test_connect(self):
        with mock.patch(ACCOUNT, return_value="4242"):
            response = self.client.post(
                reverse("etoro:connect"),
                {"api_key": "public-key", "user_key": "very-secret"},
                follow=True,
            )

        self.assertRedirects(response, reverse("etoro:detail"))
        self.assertContains(response, "The keys were verified and saved.")
        self.assertNotContains(response, "very-secret")
        connection = Connection.objects.get()
        self.assertEqual(connection.user, self.user)
        self.assertEqual(connection.portfolio.provider, "etoro")

    def test_rejected_keys(self):
        with mock.patch(ACCOUNT, side_effect=InvalidCredentials("Not accepted.")):
            response = self.client.post(
                reverse("etoro:connect"),
                {"api_key": "public-key", "user_key": "very-secret"},
            )

        self.assertContains(response, "Not accepted.")
        self.assertNotContains(response, "very-secret")
        self.assertFalse(Connection.objects.exists())

    def test_keys_for_another_account(self):
        self.create_connection()

        with mock.patch(ACCOUNT, return_value="9999"):
            response = self.client.post(
                reverse("etoro:connect"),
                {"api_key": "public-key", "user_key": "very-secret"},
            )

        self.assertContains(response, "These keys are for another eToro account.")
        self.assertEqual(Connection.objects.get().external_id, "4242")

    def test_connecting_is_rate_limited(self):
        with (
            self.settings(ETORO_CONNECT_RATE_LIMIT=(1, 3600)),
            mock.patch(
                ACCOUNT, side_effect=InvalidCredentials("Not accepted.")
            ) as account,
        ):
            for _attempt in range(2):
                response = self.client.post(
                    reverse("etoro:connect"), {"api_key": "a", "user_key": "b"}
                )

        self.assertContains(response, "Too many requests.")
        self.assertEqual(account.call_count, 1)

    def test_sync_then_choose_the_account(self):
        self.create_connection()
        self.use(
            FakeEtoro(
                positions=[position(amount="100", pnl="20")],
                history=[closed(fees="-3")],
            )
        )

        self.assertEqual(self.sync(), {"done": True, "wait": 0, "count": 3})
        response = self.client.get(reverse("etoro:detail"))
        self.assertContains(response, "170.00 USD")
        self.assertContains(response, "4 waiting")

        response = self.client.get(reverse("etoro:account"))
        self.assertContains(response, "eToro cash")
        response = self.client.post(
            reverse("etoro:account"), {"account": self.account.pk}, follow=True
        )

        self.assertRedirects(response, reverse("etoro:detail"))
        self.assertNotContains(response, "waiting")
        self.assertEqual(self.account.transactions.count(), 4)

    def test_only_free_dollar_accounts_can_be_chosen(self):
        self.create_connection()
        euro = self.create_currency(name="Euro", code="EUR")
        self.create_account(name="Euro account", currency=euro)
        taken = self.create_account(name="Taken account", currency=self.dollar)
        taken.portfolio = Portfolio.objects.create(
            owner=self.user, name="Other", provider="manual"
        )
        taken.save()

        response = self.client.get(reverse("etoro:account"))

        self.assertContains(response, "eToro cash")
        self.assertNotContains(response, "Euro account")
        self.assertNotContains(response, "Taken account")

    def test_another_users_account_cant_be_chosen(self):
        self.create_connection()
        other = self.create_user(email="other@example.com")
        theirs = self.create_account(name="Theirs", owner=other, currency=self.dollar)

        response = self.client.post(reverse("etoro:account"), {"account": theirs.pk})

        self.assertEqual(response.status_code, 200)
        theirs.refresh_from_db()
        self.assertIsNone(theirs.portfolio)

    def test_a_rate_limit_waits(self):
        self.create_connection()
        fake = self.use(FakeEtoro())
        fake.error = RateLimited("slow down", 42)

        response = self.client.post(reverse("etoro:sync"), {"start": 1}).json()

        self.assertEqual(response["wait"], 42)
        self.assertFalse(response["done"])

    def test_a_failed_sync_says_why(self):
        self.create_connection()
        fake = self.use(FakeEtoro())
        fake.error = EtoroError("eToro can't be reached.")

        response = self.client.post(reverse("etoro:sync"), {"start": 1})

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json(), {"error": "eToro can't be reached."})

    def test_sync_only_by_post(self):
        self.create_connection()

        response = self.client.get(reverse("etoro:sync"))

        self.assertEqual(response.status_code, 405)

    def test_disconnect(self):
        connection = self.create_connection()

        response = self.client.post(reverse("etoro:disconnect"))

        self.assertRedirects(response, reverse("settings:detail"))
        self.assertFalse(Connection.objects.filter(pk=connection.pk).exists())
        self.assertFalse(Portfolio.objects.exists())

    def test_the_portfolio_page_links_to_the_sync(self):
        connection = self.create_connection()

        response = self.client.get(connection.portfolio.get_absolute_url())

        self.assertContains(response, reverse("etoro:detail"))
        self.assertContains(response, reverse("etoro:account"))

    def test_a_new_account_can_be_created_for_the_trades(self):
        self.create_connection()
        self.use(FakeEtoro(positions=[position(amount="100")]))
        self.sync()

        response = self.client.get(reverse("etoro:account"))
        self.assertContains(response, "Create a new account: eToro USD")
        self.client.post(reverse("etoro:account"), {"account": "new"})

        account = self.user.accounts.get(name="eToro USD")
        self.assertEqual(account.currency, self.dollar)
        self.assertEqual(list(Portfolio.objects.get().accounts.all()), [account])
        self.assertEqual(account.transactions.count(), 1)
        response = self.client.get(reverse("etoro:account"))
        self.assertContains(
            response, f'<option value="{account.pk}" selected>eToro USD</option>'
        )

    def test_settings_link_here(self):
        url = reverse("settings:detail")
        link = f'href="{reverse("etoro:detail")}" id="etoroLink">'
        self.assertContains(self.client.get(url), link + "Connect</a>")

        self.create_connection()

        self.assertContains(self.client.get(url), link + "Open</a>")
