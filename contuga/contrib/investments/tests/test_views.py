from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from contuga.contrib.currencies.models import ExchangeRate
from contuga.mixins import TestMixin

from .. import constants, services
from ..models import Snapshot
from .utils import InvestmentsMixin


class ViewTestCase(TestCase, TestMixin, InvestmentsMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Broker EUR")
        self.portfolio = self.create_portfolio(accounts=[self.account])
        self.client.force_login(self.user)

    def set_value(self, **values):
        services.save_value(
            self.portfolio,
            **{
                "total": Decimal("1200.50"),
                "cash": Decimal("200.50"),
                "invested": Decimal("950"),
                "unrealised": Decimal("50"),
                **values,
            },
        )


class PortfolioListTestCase(ViewTestCase):
    def test_lists_own_portfolios_with_their_value(self):
        self.set_value()
        other = self.create_user(email="jane@example.com")
        self.create_portfolio(name="Theirs", owner=other)

        response = self.client.get(reverse("investments:list"))

        self.assertContains(response, "Broker")
        self.assertContains(response, "1,200.50 EUR")
        self.assertNotContains(response, "Theirs")

    def test_not_synced_yet(self):
        response = self.client.get(reverse("investments:list"))

        self.assertContains(response, "Not synced yet.")

    def test_needs_a_login(self):
        self.client.logout()

        response = self.client.get(reverse("investments:list"))

        self.assertEqual(response.status_code, 302)


class PortfolioDetailTestCase(ViewTestCase):
    def get(self):
        return self.client.get(self.portfolio.get_absolute_url())

    def test_someone_elses_portfolio_is_not_found(self):
        other = self.create_user(email="jane@example.com")
        theirs = self.create_portfolio(name="Theirs", owner=other)

        response = self.client.get(theirs.get_absolute_url())

        self.assertEqual(response.status_code, 404)

    def test_holdings_with_their_share_in_the_portfolios_currency(self):
        dollar = self.create_currency(name="Dollar", code="USD")
        ExchangeRate.objects.create(
            author=self.user,
            from_currency=dollar,
            to_currency=self.currency,
            rate=Decimal("0.5"),
            date=timezone.localdate(),
        )
        self.create_holding(quantity="3", current="100")
        self.create_holding(
            quantity="2",
            current="100",
            instrument=self.create_instrument("DOLLAR", "Dollar fund", "USD"),
        )

        response = self.get()

        rows = response.context["summary"]["holdings"]["rows"]
        self.assertEqual(
            [
                (row["holding"].instrument.name, row["value"], row["share"])
                for row in rows
            ],
            [
                ("Acme", Decimal("300"), Decimal("75")),
                ("Dollar fund", Decimal("100"), Decimal("25")),
            ],
        )
        self.assertContains(response, "allocationChart")

    def test_a_holding_without_a_rate_has_no_share(self):
        self.create_holding(
            instrument=self.create_instrument("POUND", "Pound fund", "GBP")
        )
        self.create_holding()

        response = self.get()

        holdings = response.context["summary"]["holdings"]
        self.assertEqual(holdings["missing_rates"], ["GBP"])
        self.assertEqual(
            [row["share"] for row in holdings["rows"]], [Decimal("100"), None]
        )
        self.assertContains(response, "No exchange rate for GBP")

    def test_results_and_income(self):
        self.create_trade("100", quantity="10", when=date(2025, 1, 1))
        self.create_trade(
            "80", quantity="5", side=constants.SELL, when=date(2025, 1, 2)
        )
        self.create_trade(
            "70",
            side=constants.SELL,
            realised="-5",
            currency_code="USD",
            instrument=self.create_instrument("DOLLAR", "Dollar fund", "USD"),
        )
        self.create_payment("2.50")
        self.create_payment("1.25")
        self.create_payment("0.40", kind=constants.INTEREST)

        summary = self.get().context["summary"]

        self.assertEqual(
            summary["realised"],
            [
                {"currency": "EUR", "amount": Decimal("30.00")},
                {"currency": "USD", "amount": Decimal("-5")},
            ],
        )
        self.assertEqual(
            summary["dividends"], [{"currency": "EUR", "amount": Decimal("3.75")}]
        )
        self.assertEqual(
            summary["interest"], [{"currency": "EUR", "amount": Decimal("0.40")}]
        )
        self.assertEqual(summary["trade_count"], 3)
        self.assertEqual(summary["unknown_realised"], 0)

    def test_value_over_time_needs_two_days(self):
        self.set_value()
        self.assertNotContains(self.get(), 'id="valueChart"')

        Snapshot.objects.create(
            portfolio=self.portfolio,
            date=date(2025, 1, 1),
            total=1,
            cash=1,
            invested=0,
            unrealised=0,
        )

        response = self.get()
        self.assertContains(response, 'id="valueChart"')
        self.assertEqual(
            [point["total"] for point in response.context["summary"]["snapshots"]],
            ["1.00", "1200.50"],
        )

    def test_cash_accounts(self):
        response = self.get()

        self.assertContains(response, "Broker EUR")
        self.assertEqual(list(response.context["summary"]["accounts"]), [self.account])


class InstrumentTestCase(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.acme = self.create_instrument()

    def test_shows_trades_with_results_and_payments(self):
        self.create_trade("100", quantity="10", when=date(2025, 1, 1))
        self.create_trade(
            "80", quantity="5", side=constants.SELL, when=date(2025, 1, 2)
        )
        self.create_payment("2.50")

        response = self.client.get(self.acme.get_absolute_url())

        results = [trade.result for trade in response.context["trades"]]
        self.assertEqual(results, [Decimal("30.00"), None])
        self.assertContains(response, "30.00 EUR")
        self.assertContains(response, "2.50 EUR")

    def test_set_the_sector_and_tags(self):
        tag = self.create_tag(name="Dividend")
        other = self.create_user(email="jane@example.com")
        theirs = self.create_tag(name="Theirs", author=other)

        response = self.client.post(
            self.acme.get_absolute_url(),
            {"sector": constants.INFORMATION_TECHNOLOGY, "tags": [tag.pk, theirs.pk]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.acme.tags.exists())

        response = self.client.post(
            self.acme.get_absolute_url(),
            {"sector": constants.INFORMATION_TECHNOLOGY, "tags": [tag.pk]},
        )

        self.assertRedirects(response, self.acme.get_absolute_url())
        self.acme.refresh_from_db()
        self.assertEqual(self.acme.sector, constants.INFORMATION_TECHNOLOGY)
        self.assertEqual(list(self.acme.tags.all()), [tag])

    def test_the_broker_fields_cant_be_changed(self):
        self.client.post(
            self.acme.get_absolute_url(), {"name": "Renamed", "ticker": "X"}
        )

        self.acme.refresh_from_db()
        self.assertEqual((self.acme.name, self.acme.ticker), ("Acme", "ACME"))

    def test_someone_elses_instrument_is_not_found(self):
        other = self.create_user(email="jane@example.com")
        theirs = self.create_instrument(owner=other)

        response = self.client.get(theirs.get_absolute_url())

        self.assertEqual(response.status_code, 404)


class AccountPagesTestCase(ViewTestCase):
    def test_the_accounts_list_shows_portfolios_and_investment_accounts(self):
        self.set_value()
        self.create_account(name="Bank")

        response = self.client.get(reverse("accounts:list"))

        self.assertContains(response, 'id="portfolios"')
        self.assertContains(response, "1,200.50 EUR")
        self.assertContains(response, self.portfolio.get_absolute_url(), count=2)

    def test_no_investments_section_without_portfolios(self):
        self.portfolio.delete()

        response = self.client.get(reverse("accounts:list"))

        self.assertNotContains(response, 'id="portfolios"')

    def test_the_account_page_links_its_portfolio(self):
        response = self.client.get(self.account.get_absolute_url())

        self.assertContains(response, self.portfolio.get_absolute_url())

    def test_a_trade_transaction_shows_its_trade(self):
        trade = self.create_trade("100", quantity="4", price="25")
        services.book_trades(self.portfolio)
        trade.refresh_from_db()

        response = self.client.get(
            reverse("transactions:detail", args=[trade.transaction_id])
        )

        self.assertContains(response, 'id="trade"')
        self.assertContains(response, self.create_instrument().get_absolute_url())
