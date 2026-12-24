from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from contuga.contrib.currencies.models import ExchangeRate
from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.mixins import TestMixin

from .. import constants, manual
from ..forms import PaymentForm
from ..models import Holding, Instrument, Payment, Portfolio, Trade
from .utils import InvestmentsMixin


class ManualTestCase(TestCase, TestMixin, InvestmentsMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Bonds EUR")
        self.portfolio = self.create_portfolio(
            name="Bonds", accounts=[self.account], provider=constants.MANUAL
        )
        self.bond = self.create_instrument("BG2030", "Bulgaria 2030")
        self.client.force_login(self.user)

    def url(self, name, *args):
        return reverse(f"investments:{name}", args=[self.portfolio.pk, *args])

    def add_trade(self, **data):
        return self.client.post(
            self.url("trade_create"),
            {
                "side": constants.BUY,
                "date": "2025-03-01",
                "instrument": self.bond.pk,
                "quantity": "10",
                "price": "100",
                "fees": "5",
                **data,
            },
        )

    def holding(self):
        return Holding.objects.get(portfolio=self.portfolio, instrument=self.bond)


class ServiceTestCase(ManualTestCase):
    def test_value_includes_fees(self):
        self.assertEqual(
            manual.trade_value(True, Decimal("3"), Decimal("10"), Decimal("1")),
            Decimal("31.00"),
        )
        self.assertEqual(
            manual.trade_value(False, Decimal("3"), Decimal("10"), Decimal("1")),
            Decimal("29.00"),
        )

    def test_refresh_keeps_prices_and_values_the_portfolio(self):
        self.account.balance = Decimal("500")
        self.account.save()
        self.create_trade("1000", quantity="10", instrument=self.bond)
        manual.refresh(self.portfolio)
        holding = self.holding()
        holding.current_price = Decimal("110")
        holding.save()

        self.create_trade("520", quantity="5", instrument=self.bond)
        manual.refresh(self.portfolio)

        holding = self.holding()
        self.assertEqual(holding.quantity, Decimal("15"))
        self.assertEqual(holding.current_price, Decimal("110"))
        self.assertEqual(holding.unrealised, Decimal("130.00"))
        self.portfolio.refresh_from_db()
        self.assertEqual(self.portfolio.invested, Decimal("1520.00"))
        self.assertEqual(self.portfolio.total, Decimal("2150.00"))
        self.assertEqual(self.portfolio.snapshots.count(), 1)

    def test_holdings_in_another_currency_are_converted(self):
        dollar = self.create_currency(name="Dollar", code="USD")
        ExchangeRate.objects.create(
            author=self.user,
            from_currency=dollar,
            to_currency=self.currency,
            rate=Decimal("0.5"),
            date=date(2025, 1, 1),
        )
        fund = self.create_instrument("FUND", "Fund", "USD")
        self.create_trade("200", instrument=fund, currency_code="USD")

        manual.refresh(self.portfolio)

        self.portfolio.refresh_from_db()
        self.assertEqual(self.portfolio.invested, Decimal("100.00"))

    def test_holdings_without_a_rate_are_left_out_of_the_value(self):
        self.create_currency(name="Dollar", code="USD")
        fund = self.create_instrument("FUND", "Fund", "USD")
        self.create_trade("200", instrument=fund, currency_code="USD")
        self.create_trade("100", instrument=self.bond)

        manual.refresh(self.portfolio)

        self.portfolio.refresh_from_db()
        self.assertEqual(self.portfolio.invested, Decimal("100.00"))
        fund_holding = self.portfolio.holdings.get(instrument=fund)
        self.assertIsNone(fund_holding.unrealised)

    def test_sold_out_leaves_no_holding(self):
        self.create_trade("100", instrument=self.bond)
        self.create_trade("120", side=constants.SELL, instrument=self.bond)

        manual.refresh(self.portfolio)

        self.assertFalse(self.portfolio.holdings.exists())


class TradeViewsTestCase(ManualTestCase):
    def test_add_books_a_transaction(self):
        response = self.add_trade()

        self.assertRedirects(response, self.portfolio.get_absolute_url())
        trade = Trade.objects.get()
        self.assertEqual(trade.value, Decimal("1005.00"))
        self.assertEqual(trade.currency_code, "EUR")
        self.assertEqual(trade.transaction.type, EXPENDITURE)
        self.assertEqual(trade.transaction.amount, Decimal("1005.00"))
        self.assertEqual(trade.transaction.description, "Bought: Bulgaria 2030")
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("-1005.00"))
        self.assertEqual(self.holding().average_price, Decimal("100.5"))

    def test_a_new_instrument(self):
        response = self.add_trade(
            instrument="", ticker="GOLD", name="Gold coin", currency_code="eur"
        )

        self.assertEqual(response.status_code, 302)
        instrument = Instrument.objects.get(ticker="GOLD")
        self.assertEqual(instrument.name, "Gold coin")
        self.assertEqual(instrument.currency_code, "EUR")

    def test_an_existing_ticker_is_reused(self):
        self.add_trade(instrument="", ticker="BG2030")

        self.assertEqual(Instrument.objects.count(), 1)
        self.assertEqual(Trade.objects.get().instrument, self.bond)

    def test_an_instrument_or_a_ticker_is_needed(self):
        response = self.add_trade(instrument="")

        self.assertFormError(
            response.context["form"],
            "instrument",
            "Choose an instrument or enter a ticker.",
        )

    def test_a_new_instrument_needs_a_currency(self):
        response = self.add_trade(instrument="", ticker="GOLD")

        self.assertIn("currency_code", response.context["form"].errors)
        self.assertFalse(Instrument.objects.filter(ticker="GOLD").exists())

    def test_cannot_sell_more_than_held_on_the_day(self):
        self.add_trade(date="2025-03-01")

        early = self.add_trade(side=constants.SELL, date="2025-02-28", quantity="1")
        too_many = self.add_trade(side=constants.SELL, quantity="11")

        self.assertIn("quantity", early.context["form"].errors)
        self.assertIn("Only 10 were held", str(too_many.context["form"].errors))
        self.assertEqual(Trade.objects.count(), 1)

    def test_selling_closes_the_position(self):
        self.add_trade()

        response = self.add_trade(
            side=constants.SELL, date="2025-06-01", price="110", fees="0"
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.portfolio.holdings.exists())
        sale = Trade.objects.get(side=constants.SELL)
        self.assertEqual(sale.transaction.type, INCOME)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("95.00"))

    def test_editing_a_sale_doesnt_count_it_against_itself(self):
        self.add_trade()
        self.add_trade(side=constants.SELL, date="2025-06-01", quantity="10")
        sale = Trade.objects.get(side=constants.SELL)
        data = {
            "side": constants.SELL,
            "date": "2025-06-01",
            "instrument": self.bond.pk,
            "price": "120",
            "fees": "0",
        }

        response = self.client.post(
            self.url("trade_update", sale.pk), {**data, "quantity": "10"}
        )
        too_many = self.client.post(
            self.url("trade_update", sale.pk), {**data, "quantity": "11"}
        )

        self.assertEqual(response.status_code, 302)
        sale.refresh_from_db()
        self.assertEqual(sale.value, Decimal("1200.00"))
        self.assertIn("Only 10 were held", str(too_many.context["form"].errors))

    def test_a_new_ticker_cant_be_sold(self):
        response = self.add_trade(
            side=constants.SELL, instrument="", ticker="GOLD", currency_code="EUR"
        )

        self.assertIn(
            "Nothing of this instrument was held.",
            str(response.context["form"].errors),
        )
        self.assertFalse(Instrument.objects.filter(ticker="GOLD").exists())

    def test_numbers_that_make_no_sense_are_refused(self):
        for field, value, message in (
            ("quantity", "0", "Enter a quantity above zero."),
            ("price", "-1", "Enter a price of zero or more."),
            ("fees", "-1", "Enter fees of zero or more."),
        ):
            with self.subTest(field):
                response = self.add_trade(**{field: value})
                self.assertEqual(response.context["form"].errors[field], [message])
        self.assertFalse(Trade.objects.exists())

    def test_sell_link_prefills_the_holding(self):
        self.add_trade()

        response = self.client.get(
            self.url("trade_create"),
            {"side": "sell", "instrument": self.bond.pk},
        )

        form = response.context["form"]
        self.assertEqual(form.initial["side"], constants.SELL)
        self.assertEqual(form.initial["instrument"], self.bond)
        self.assertEqual(form.initial["quantity"], "10")

    def test_edit_rebooks_the_transaction(self):
        self.add_trade()
        trade = Trade.objects.get()
        old_transaction = trade.transaction_id

        response = self.client.post(
            self.url("trade_update", trade.pk),
            {
                "side": constants.BUY,
                "date": "2025-03-02",
                "instrument": self.bond.pk,
                "quantity": "10",
                "price": "90",
                "fees": "",
            },
        )

        self.assertEqual(response.status_code, 302)
        trade.refresh_from_db()
        self.assertNotEqual(trade.transaction_id, old_transaction)
        self.assertEqual(trade.transaction.amount, Decimal("900.00"))
        self.assertEqual(trade.transaction.date, date(2025, 3, 2))
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("-900.00"))

    def test_delete_removes_its_transaction(self):
        self.add_trade()
        trade = Trade.objects.get()

        response = self.client.post(self.url("trade_delete", trade.pk))

        self.assertRedirects(response, self.portfolio.get_absolute_url())
        self.assertFalse(Trade.objects.exists())
        self.assertFalse(self.account.transactions.exists())
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("0"))
        self.assertFalse(self.portfolio.holdings.exists())

    def test_synced_portfolios_cannot_be_changed(self):
        synced = self.create_portfolio(name="T212")

        response = self.client.get(
            reverse("investments:trade_create", args=[synced.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_someone_elses_portfolio_is_not_found(self):
        other = self.create_user(email="jane@example.com")
        theirs = self.create_portfolio(
            name="Theirs", owner=other, provider=constants.MANUAL
        )

        response = self.client.get(
            reverse("investments:trade_create", args=[theirs.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_needs_a_login(self):
        self.client.logout()

        response = self.client.get(self.url("trade_create"))

        self.assertEqual(response.status_code, 302)


class PaymentViewsTestCase(ManualTestCase):
    def test_form_suggests_the_portfolio_currency(self):
        self.assertEqual(
            PaymentForm(self.portfolio).initial["currency_code"], self.currency.code
        )

    def test_form_has_no_suggested_currency_for_a_portfolio_without_one(self):
        self.portfolio.currency = None

        self.assertNotIn("currency_code", PaymentForm(self.portfolio).initial)

    def test_add_edit_and_delete(self):
        response = self.client.post(
            self.url("payment_create"),
            {
                "kind": constants.DIVIDEND,
                "date": "2025-04-01",
                "instrument": self.bond.pk,
                "amount": "12",
                "withheld_tax": "0.60",
                "currency_code": "eur",
            },
        )
        self.assertRedirects(response, self.portfolio.get_absolute_url())
        payment = Payment.objects.get()
        self.assertEqual(payment.currency_code, "EUR")
        self.assertEqual(payment.withheld_tax, Decimal("0.60"))

        self.client.post(
            self.url("payment_update", payment.pk),
            {
                "kind": constants.INTEREST,
                "date": "2025-04-01",
                "amount": "3",
                "currency_code": "EUR",
            },
        )
        payment.refresh_from_db()
        self.assertEqual(payment.kind, constants.INTEREST)
        self.assertIsNone(payment.instrument)

        self.client.post(self.url("payment_delete", payment.pk))
        self.assertFalse(Payment.objects.exists())

    def test_payments_are_booked_as_income(self):
        self.client.post(
            self.url("payment_create"),
            {
                "kind": constants.DIVIDEND,
                "date": "2025-04-01",
                "instrument": self.bond.pk,
                "amount": "12",
                "currency_code": "EUR",
            },
        )
        payment = Payment.objects.get()
        transaction = payment.transaction
        self.assertEqual(transaction.account, self.account)
        self.assertEqual(transaction.type, INCOME)
        self.assertEqual(transaction.amount, Decimal("12"))
        self.assertEqual(transaction.date, date(2025, 4, 1))
        self.assertEqual(transaction.description, "Dividend: Bulgaria 2030")
        self.portfolio.refresh_from_db()
        self.assertEqual(self.portfolio.cash, Decimal("12"))

        self.client.post(
            self.url("payment_update", payment.pk),
            {
                "kind": constants.INTEREST,
                "date": "2025-04-03",
                "amount": "3",
                "currency_code": "EUR",
            },
        )
        rows = [
            (transaction.amount, transaction.date, transaction.description)
            for transaction in self.account.transactions.all()
        ]
        self.assertEqual(rows, [(Decimal("3"), date(2025, 4, 3), "Interest: Bonds")])

        self.client.post(self.url("payment_delete", payment.pk))
        self.assertFalse(self.account.transactions.exists())
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, 0)

    def test_a_payment_in_another_currency_waits_for_its_account(self):
        self.client.post(
            self.url("payment_create"),
            {
                "kind": constants.INTEREST,
                "date": "2025-04-01",
                "amount": "5",
                "currency_code": "USD",
            },
        )

        payment = Payment.objects.get()
        self.assertFalse(payment.booked)
        self.assertFalse(self.account.transactions.exists())

    def test_another_portfolios_payment_cant_be_changed_here(self):
        synced = self.create_portfolio(name="eToro", provider=constants.ETORO)
        theirs = self.create_payment("5", portfolio=synced, instrument=self.bond)

        for name in ("payment_update", "payment_delete"):
            with self.subTest(name):
                response = self.client.post(
                    self.url(name, theirs.pk),
                    {
                        "kind": constants.INTEREST,
                        "date": "2025-04-01",
                        "amount": "1",
                        "currency_code": "EUR",
                    },
                )
                self.assertEqual(response.status_code, 404)
        theirs.refresh_from_db()
        self.assertEqual(theirs.amount, Decimal("5"))

    def test_payment_numbers_and_currency_are_checked(self):
        for field, value, message in (
            ("amount", "0", "Enter an amount above zero."),
            ("currency_code", "EU", "Enter a three-letter currency code."),
            ("currency_code", "E1R", "Enter a three-letter currency code."),
        ):
            with self.subTest(value):
                response = self.client.post(
                    self.url("payment_create"),
                    {
                        "kind": constants.INTEREST,
                        "date": "2025-04-01",
                        "amount": "3",
                        "currency_code": "EUR",
                        field: value,
                    },
                )
                self.assertIn(message, response.context["form"].errors[field])
        self.assertFalse(Payment.objects.exists())

    def test_without_an_account_nothing_is_booked_or_left_behind(self):
        self.account.portfolio = None
        self.account.save()
        self.add_trade()
        self.client.post(
            self.url("payment_create"),
            {
                "kind": constants.INTEREST,
                "date": "2025-04-01",
                "amount": "3",
                "currency_code": "EUR",
            },
        )
        trade, payment = Trade.objects.get(), Payment.objects.get()
        self.assertIsNone(trade.transaction)
        self.assertIsNone(payment.transaction)

        self.client.post(self.url("trade_delete", trade.pk))
        self.client.post(self.url("payment_delete", payment.pk))

        self.assertFalse(Trade.objects.exists())
        self.assertFalse(Payment.objects.exists())
        self.assertFalse(self.account.transactions.exists())

    def test_a_dividend_needs_its_instrument(self):
        response = self.client.post(
            self.url("payment_create"),
            {
                "kind": constants.DIVIDEND,
                "date": "2025-04-01",
                "amount": "12",
                "currency_code": "EUR",
            },
        )

        self.assertIn("instrument", response.context["form"].errors)

    def test_defaults_to_the_portfolios_currency(self):
        response = self.client.get(self.url("payment_create"))

        self.assertEqual(response.context["form"].initial["currency_code"], "EUR")


class PortfolioViewsTestCase(ManualTestCase):
    def test_create_links_accounts(self):
        cash = self.create_account(name="Cash USD")

        response = self.client.post(
            reverse("investments:create"),
            {"name": "Gold", "currency": self.currency.pk, "accounts": [cash.pk]},
        )

        portfolio = Portfolio.objects.get(name="Gold")
        self.assertRedirects(response, portfolio.get_absolute_url())
        self.assertEqual(portfolio.provider, constants.MANUAL)
        self.assertEqual(list(portfolio.accounts.all()), [cash])
        self.assertIsNotNone(portfolio.synced_at)

    def test_accounts_of_other_portfolios_are_not_offered(self):
        response = self.client.get(reverse("investments:create"))

        self.assertNotIn(
            self.account, response.context["form"].fields["accounts"].queryset
        )

    def test_one_account_per_currency(self):
        other = self.create_account(name="Other EUR")

        response = self.client.post(
            reverse("investments:update", args=[self.portfolio.pk]),
            {
                "name": "Bonds",
                "currency": self.currency.pk,
                "accounts": [self.account.pk, other.pk],
            },
        )

        self.assertIn("accounts", response.context["form"].errors)

    def test_linking_an_account_books_waiting_trades(self):
        self.account.portfolio = None
        self.account.save()
        self.create_trade("100", instrument=self.bond)

        self.client.post(
            reverse("investments:update", args=[self.portfolio.pk]),
            {
                "name": "Bonds",
                "currency": self.currency.pk,
                "accounts": [self.account.pk],
            },
        )

        self.assertTrue(Trade.objects.get().booked)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("-100"))

    def test_linking_an_account_books_waiting_payments(self):
        self.account.portfolio = None
        self.account.save()
        self.create_payment("12", instrument=self.bond)

        self.client.post(
            reverse("investments:update", args=[self.portfolio.pk]),
            {
                "name": "Bonds",
                "currency": self.currency.pk,
                "accounts": [self.account.pk],
            },
        )

        self.assertTrue(Payment.objects.get().booked)
        self.account.refresh_from_db()
        self.assertEqual(self.account.balance, Decimal("12"))

    def test_delete_keeps_the_transactions(self):
        self.add_trade()

        response = self.client.post(
            reverse("investments:delete", args=[self.portfolio.pk])
        )

        self.assertRedirects(response, reverse("investments:list"))
        self.assertFalse(Portfolio.objects.filter(pk=self.portfolio.pk).exists())
        self.assertEqual(self.account.transactions.count(), 1)
        self.account.refresh_from_db()
        self.assertIsNone(self.account.portfolio)

    def test_synced_portfolios_cannot_be_deleted_here(self):
        synced = self.create_portfolio(name="T212")

        response = self.client.post(reverse("investments:delete", args=[synced.pk]))

        self.assertEqual(response.status_code, 404)

    def test_detail_shows_the_manual_actions(self):
        self.add_trade()

        response = self.client.get(self.portfolio.get_absolute_url())

        self.assertContains(response, 'id="addTrade"')
        self.assertContains(response, 'id="updatePrices"')
        self.assertContains(response, "edit-trade")
        self.assertContains(response, "?side=sell")

    def test_synced_portfolios_have_no_manual_actions(self):
        synced = self.create_portfolio(name="T212")

        response = self.client.get(synced.get_absolute_url())

        self.assertNotContains(response, 'id="addTrade"')


class PricesViewTestCase(ManualTestCase):
    def test_update_prices(self):
        self.add_trade(fees="0")
        holding = self.holding()

        response = self.client.post(
            self.url("prices"),
            {
                "form-TOTAL_FORMS": "1",
                "form-INITIAL_FORMS": "1",
                "form-0-id": holding.pk,
                "form-0-current_price": "120",
            },
        )

        self.assertRedirects(response, self.portfolio.get_absolute_url())
        self.assertEqual(self.holding().current_price, Decimal("120"))
        self.portfolio.refresh_from_db()
        self.assertEqual(self.portfolio.unrealised, Decimal("200.00"))

    def test_a_negative_price_is_refused(self):
        self.add_trade(fees="0")
        holding = self.holding()

        response = self.client.post(
            self.url("prices"),
            {
                "form-TOTAL_FORMS": "1",
                "form-INITIAL_FORMS": "1",
                "form-0-id": holding.pk,
                "form-0-current_price": "-5",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter a price of zero or more.")
        self.assertEqual(self.holding().current_price, Decimal("100"))

    def test_only_this_portfolios_holdings(self):
        other = self.create_portfolio(name="Other", provider=constants.MANUAL)
        theirs = self.create_holding(portfolio=other, instrument=self.bond)

        self.client.post(
            self.url("prices"),
            {
                "form-TOTAL_FORMS": "1",
                "form-INITIAL_FORMS": "1",
                "form-0-id": theirs.pk,
                "form-0-current_price": "1",
            },
        )

        theirs.refresh_from_db()
        self.assertEqual(theirs.current_price, Decimal("120"))
