from datetime import date
from decimal import Decimal

from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from contuga.mixins import TestMixin

from .. import constants, views
from .utils import InvestmentsMixin


class APITestCase(APITestCase, TestMixin, InvestmentsMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.user.settings.base_currency = self.currency
        self.user.settings.save()
        self.account = self.create_account(name="Broker EUR")
        self.portfolio = self.create_portfolio(accounts=[self.account])
        self.acme = self.create_instrument(sector=constants.HEALTH_CARE)
        token, _ = Token.objects.get_or_create(user=self.user)
        self.client = APIClient(HTTP_AUTHORIZATION="Token " + token.key)

        other = self.create_user(email="jane@example.com")
        self.theirs = self.create_portfolio(name="Theirs", owner=other)
        their_instrument = self.create_instrument("THEM", owner=other)
        their_trade = self.create_trade(
            portfolio=self.theirs, instrument=their_instrument
        )
        their_payment = self.create_payment(
            portfolio=self.theirs, instrument=their_instrument
        )
        self.others_objects = {
            "portfolio": self.theirs,
            "instrument": their_instrument,
            "trade": their_trade,
            "payment": their_payment,
        }

    def absolute(self, name, pk):
        return "http://testserver" + reverse(f"{name}-detail", args=[pk])


class ListTestCase(APITestCase):
    def test_portfolios_with_accounts_and_holdings(self):
        self.create_holding("2", "50", "60", instrument=self.acme)

        response = self.client.get(reverse("portfolio-list"))

        self.assertEqual(response.status_code, 200)
        [portfolio] = response.json()["results"]
        self.assertEqual(portfolio["name"], "Broker")
        self.assertEqual(
            portfolio["accounts"], [self.absolute("account", self.account.pk)]
        )
        [holding] = portfolio["holdings"]
        self.assertEqual(
            holding["instrument"], self.absolute("instrument", self.acme.pk)
        )
        self.assertEqual(Decimal(holding["value"]), Decimal("120"))
        self.assertEqual(Decimal(holding["cost"]), Decimal("100"))

    def test_only_own_instruments(self):
        response = self.client.get(reverse("instrument-list"))

        [instrument] = response.json()["results"]
        self.assertEqual(instrument["ticker"], "ACME")
        self.assertEqual(instrument["sector"], constants.HEALTH_CARE)

    def test_trades_newest_first(self):
        older = self.create_trade("100", when=date(2025, 1, 1))
        newer = self.create_trade("50", side=constants.SELL, when=date(2025, 2, 1))

        response = self.client.get(reverse("trade-list"))

        urls = [trade["url"] for trade in response.json()["results"]]
        self.assertEqual(
            urls, [self.absolute("trade", newer.pk), self.absolute("trade", older.pk)]
        )
        self.assertEqual(response.json()["results"][0]["side"], "sell")

    def test_payments(self):
        self.create_payment("3.50", withheld_tax="0.50")

        response = self.client.get(reverse("payment-list"))

        [payment] = response.json()["results"]
        self.assertEqual(payment["amount"], "3.50")
        self.assertEqual(payment["withheld_tax"], "0.50")

    def test_someone_elses_objects_are_not_found(self):
        for name, theirs in self.others_objects.items():
            with self.subTest(name=name):
                response = self.client.get(self.absolute(name, theirs.pk))

                self.assertEqual(response.status_code, 404)

    def test_details(self):
        own = {
            "portfolio": self.portfolio,
            "instrument": self.acme,
            "trade": self.create_trade("100", instrument=self.acme),
            "payment": self.create_payment("3.50", instrument=self.acme),
        }
        for name, instance in own.items():
            with self.subTest(name=name):
                url = self.absolute(name, instance.pk)
                response = self.client.get(url)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["url"], url)

    def test_read_only(self):
        for name in self.others_objects:
            with self.subTest(name=name):
                response = self.client.post(reverse(f"{name}-list"), {"name": "New"})

                self.assertEqual(response.status_code, 405)

        url = self.absolute("portfolio", self.portfolio.pk)
        self.assertEqual(self.client.delete(url).status_code, 405)

    def test_the_account_links_its_portfolio(self):
        response = self.client.get(reverse("account-detail", args=[self.account.pk]))

        self.assertEqual(
            response.json()["portfolio"], self.absolute("portfolio", self.portfolio.pk)
        )

    def test_needs_a_login(self):
        response = APIClient().get(reverse("trade-list"))

        self.assertEqual(response.status_code, 403)


class AnalyticsTestCase(APITestCase):
    def url(self, report):
        return reverse(f"investment-analytics-{report}")

    def test_trades(self):
        self.create_trade("100", when=date(2025, 1, 10))
        self.create_trade("130", side=constants.SELL, when=date(2025, 2, 10))

        response = self.client.get(self.url("trades"), {"unit": "months"})

        data = response.json()
        self.assertEqual(data["currency"], "EUR")
        self.assertEqual(data["missing_rates"], [])
        self.assertEqual(data["activity"]["labels"], ["2025-01", "2025-02"])
        self.assertEqual(data["activity"]["sells"], [0, 1])
        self.assertEqual(data["summary"]["result"], "30.00")
        self.assertEqual(
            data["summary"]["single"]["instrument"],
            self.absolute("instrument", self.acme.pk),
        )

    def test_income(self):
        self.create_payment("10", when=date(2025, 3, 1))

        data = self.client.get(self.url("income")).json()

        self.assertEqual(data["income"]["dividends"], ["10.00"])
        self.assertEqual(data["summary"]["count"], 1)

    def test_allocation(self):
        self.create_holding("1", "50", "80", instrument=self.acme)

        data = self.client.get(self.url("allocation")).json()

        self.assertEqual(
            data["by_sector"], [{"label": "Health care", "value": "80.00"}]
        )

    def test_sales_and_missing_rates(self):
        fund = self.create_instrument("FUND", "Fund", "USD")
        self.create_trade("100", instrument=fund, currency_code="USD")
        self.create_trade(
            "120",
            side=constants.SELL,
            when=date(2025, 10, 1),
            instrument=fund,
            currency_code="USD",
        )

        data = self.client.get(self.url("sales")).json()

        [row] = data["rows"]
        self.assertEqual(row["result"], "20.00")
        self.assertIsNone(row["converted_result"])
        self.assertEqual(data["totals"]["unknown"], 1)
        self.assertEqual(data["missing_rates"], ["USD"])

    def test_payments(self):
        self.user.settings.dividend_tax_rate = Decimal("5")
        self.user.settings.save()
        self.create_payment("100")

        data = self.client.get(self.url("payments")).json()

        self.assertEqual(data["rows"][0]["tax_due"], "5.00")
        self.assertEqual(data["totals"]["tax_due"], "5.00")

    def test_bad_filters(self):
        response = self.client.get(self.url("trades"), {"portfolio": self.theirs.pk})

        self.assertEqual(response.status_code, 400)
        self.assertIn("portfolio", response.json())

    def test_other_users_data_is_left_out(self):
        data = self.client.get(self.url("trades")).json()

        self.assertEqual(data["summary"]["buys"], 0)


class AuthenticationTestCase(APITestCase):
    def test_anonymous_users_are_rejected(self):
        response = APIClient().get(reverse("trade-list"))

        self.assertEqual(response.status_code, 403)

    def test_schema_introspection_lists_nothing_without_a_user(self):
        view = views.TradeViewSet()
        view.swagger_fake_view = True

        self.assertFalse(view.get_queryset().exists())
