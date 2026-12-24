import csv
import io
from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from contuga.contrib.currencies.models import ExchangeRate
from contuga.mixins import TestMixin

from .. import constants, reports
from ..forms import AnalyticsFilterForm
from .utils import InvestmentsMixin

URL = reverse("investments:analytics")


class AnalyticsTestCase(TestCase, TestMixin, InvestmentsMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.user.settings.base_currency = self.currency
        self.user.settings.save()
        self.portfolio = self.create_portfolio()
        self.acme = self.create_instrument(sector=constants.INFORMATION_TECHNOLOGY)
        self.client.force_login(self.user)

    def get(self, **params):
        return self.client.get(URL, params)

    def rows(self, response):
        content = response.content.decode("utf-8").lstrip("﻿")
        return list(csv.reader(io.StringIO(content)))


class FilterFormTestCase(AnalyticsTestCase):
    def filters(self, data):
        return AnalyticsFilterForm(self.user, data).filters()

    def test_no_data_means_no_filters(self):
        filters = AnalyticsFilterForm(self.user).filters()

        self.assertEqual(filters, reports.Filters())

    def test_sector_and_status(self):
        held = self.filters({"sector": str(constants.INFORMATION_TECHNOLOGY)})
        without = self.filters({"sector": reports.NO_SECTOR, "held": "sold"})

        self.assertEqual(held.sector, constants.INFORMATION_TECHNOLOGY)
        self.assertEqual(without.sector, reports.NO_SECTOR)
        self.assertIs(without.held, False)
        self.assertIs(self.filters({"held": "held"}).held, True)
        self.assertIsNone(self.filters({}).held)

    def test_only_own_portfolios_instruments_and_tags(self):
        other = self.create_user(email="jane@example.com")
        theirs = self.create_portfolio(name="Theirs", owner=other)
        their_instrument = self.create_instrument("THEM", owner=other)
        unused = self.create_tag(name="Unused")
        used = self.create_tag(name="Growth")
        self.acme.tags.add(used)

        form = AnalyticsFilterForm(self.user)

        self.assertEqual(list(form.fields["portfolio"].queryset), [self.portfolio])
        self.assertNotIn(their_instrument, form.fields["instrument"].queryset)
        self.assertEqual(list(form.fields["tag"].queryset), [used])
        self.assertNotIn(unused, form.fields["tag"].queryset)
        self.assertFalse(
            AnalyticsFilterForm(self.user, {"portfolio": theirs.pk}).is_valid()
        )

    def test_start_after_end_is_refused_and_ignored(self):
        form = AnalyticsFilterForm(
            self.user, {"start_date": "2025-05-01", "end_date": "2025-04-01"}
        )

        self.assertFalse(form.is_valid())
        self.assertIn("start_date", form.errors)
        self.assertIsNone(form.filters().start_date)


class AnalyticsViewTestCase(AnalyticsTestCase):
    def test_needs_a_login(self):
        self.client.logout()

        self.assertEqual(self.get().status_code, 302)

    def test_no_data(self):
        response = self.get()

        self.assertContains(response, "No data")
        self.assertNotContains(response, 'id="tradeSummary"')

    def test_trades_tab_by_default(self):
        self.create_trade("100", when=date(2025, 1, 10))
        self.create_trade("150", side=constants.SELL, when=date(2025, 3, 5), fees="2")

        response = self.get(unit=reports.MONTHS)

        self.assertContains(response, 'id="tradeSummary"')
        self.assertContains(response, "50.00 EUR")
        self.assertContains(response, "2.00 EUR")
        activity = response.context["activity"]
        self.assertEqual(activity["labels"], ["2025-01", "2025-02", "2025-03"])
        self.assertEqual(
            activity["bought"], [Decimal("100.00"), Decimal("0.00"), Decimal("0.00")]
        )
        self.assertEqual(activity["sells"], [0, 0, 1])
        self.assertContains(response, 'id="activity-data"')

    def test_months_are_shown_when_no_unit_is_given(self):
        response = self.get(tab="income")

        self.assertEqual(response.context["form"]["unit"].value(), reports.MONTHS)

    def test_an_unknown_tab_shows_trades(self):
        self.create_trade()

        response = self.get(tab="nonsense")

        self.assertEqual(response.context["tab"], "trades")

    def test_tabs_keep_the_filters(self):
        self.create_trade()

        response = self.get(tab="income", unit=reports.YEARS)

        urls = [tab["url"] for tab in response.context["tabs"]]
        self.assertTrue(all("unit=years" in url for url in urls))
        self.assertIn("tab=sales", urls[3])

    def test_income_tab(self):
        self.create_payment("12", when=date(2025, 2, 3), withheld_tax="3")
        self.create_payment("4", kind=constants.INTEREST, when=date(2025, 2, 28))

        response = self.get(tab="income")

        self.assertContains(response, 'id="paymentSummary"')
        self.assertContains(response, "12.00 EUR")
        self.assertContains(response, "20.0%")
        income = response.context["income"]
        self.assertEqual(income["dividends"], [Decimal("12.00")])
        self.assertEqual(income["interest"], [Decimal("4.00")])
        self.assertEqual(
            [series["label"] for series in income["by_instrument"]],
            ["Acme", "Interest"],
        )

    def test_allocation_tab(self):
        fund = self.create_instrument("FUND", "Fund")
        self.create_holding("2", "100", "150", instrument=self.acme)
        self.create_holding("1", "50", "40", instrument=fund)

        response = self.get(tab="allocation")

        self.assertContains(response, 'id="valueByInstrumentChart"')
        self.assertEqual(
            response.context["allocation"]["by_sector"],
            [
                {"label": "Information technology", "value": Decimal("300.00")},
                {"label": "No sector", "value": Decimal("40.00")},
            ],
        )
        self.assertContains(response, "Nothing to show.")

    def test_filters_narrow_the_report(self):
        fund = self.create_instrument("FUND", "Fund")
        self.create_trade("100", instrument=self.acme)
        self.create_trade("70", instrument=fund)

        response = self.get(sector=reports.NO_SECTOR)

        self.assertEqual(response.context["trade_summary"]["bought"], Decimal("70"))

    def test_someone_elses_portfolio_cannot_be_chosen(self):
        other = self.create_user(email="jane@example.com")
        theirs = self.create_portfolio(name="Theirs", owner=other)
        self.create_trade("80", portfolio=theirs)
        self.create_trade("100")

        response = self.get(portfolio=theirs.pk)

        self.assertIn("portfolio", response.context["form"].errors)
        self.assertEqual(response.context["trade_summary"]["bought"], Decimal("100"))

    def test_missing_rates_are_named(self):
        self.create_trade("100", currency_code="USD")

        response = self.get()

        self.assertContains(response, 'id="missingRates"')
        self.assertContains(response, "Amounts in USD are left out")

    def test_without_a_currency_the_user_is_told_to_pick_one(self):
        self.user.settings.base_currency = None
        self.user.settings.save()
        self.portfolio.currency = None
        self.portfolio.save()
        self.create_trade()

        response = self.get()

        self.assertContains(response, 'id="noCurrency"')


class SalesReportTestCase(AnalyticsTestCase):
    def setUp(self):
        super().setUp()
        dollar = self.create_currency(name="Dollar", code="USD")
        ExchangeRate.objects.create(
            author=self.user,
            from_currency=dollar,
            to_currency=self.currency,
            rate=Decimal("0.5"),
            date=date(2025, 1, 1),
        )
        self.fund = self.create_instrument("FUND", "Fund", "USD")
        self.create_trade("200", instrument=self.fund, currency_code="USD")
        self.create_trade(
            "300",
            side=constants.SELL,
            when=date(2025, 10, 1),
            instrument=self.fund,
            currency_code="USD",
        )

    def test_rows_and_totals(self):
        self.user.settings.sale_tax_rate = Decimal("10")
        self.user.settings.save()

        response = self.get(tab="sales")

        self.assertContains(response, 'id="salesReport"')
        self.assertContains(response, "300.00 USD")
        self.assertContains(response, 'id="exportReport"')
        totals = response.context["sales"]["totals"]
        self.assertEqual(totals["result"], Decimal("50.00"))
        self.assertEqual(totals["tax_due"], Decimal("5.00"))
        self.assertContains(response, "Tax on sales")

    def test_csv(self):
        response = self.get(tab="sales", export="csv")

        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn('filename="sales.csv"', response["Content-Disposition"])
        header, *rows = self.rows(response)
        self.assertEqual(header[-1], "Profit or loss in EUR")
        self.assertEqual(
            rows,
            [
                [
                    "2025-10-01",
                    "Fund",
                    "FUND",
                    "1",
                    "USD",
                    "300.00",
                    "200.00",
                    "100.00",
                    "0.5",
                    "150.00",
                    "100.00",
                    "50.00",
                ]
            ],
        )

    def test_csv_follows_the_filters(self):
        response = self.get(tab="sales", export="csv", end_date="2025-09-30")

        self.assertEqual(len(self.rows(response)), 1)

    def test_export_only_on_report_tabs(self):
        response = self.get(tab="trades", export="csv")

        self.assertEqual(response["Content-Type"], "text/html; charset=utf-8")
        self.assertNotContains(response, 'id="exportReport"')


class PaymentReportTestCase(AnalyticsTestCase):
    def test_rows_totals_and_tax_due(self):
        self.user.settings.dividend_tax_rate = Decimal("5")
        self.user.settings.save()
        self.create_payment("100", when=date(2025, 3, 1))
        self.create_payment("2", kind=constants.INTEREST, when=date(2025, 4, 1))

        response = self.get(tab="payments")

        self.assertContains(response, 'id="paymentsReport"')
        self.assertContains(response, "Tax due")
        totals = response.context["payments"]["totals"]
        self.assertEqual(totals["amount"], Decimal("102.00"))
        self.assertEqual(totals["tax_due"], Decimal("5.00"))

    def test_no_tax_column_without_a_rate(self):
        self.create_payment("100")

        response = self.get(tab="payments")

        self.assertNotContains(response, "Tax due")

    def test_csv(self):
        self.create_payment("8", when=date(2025, 3, 1), withheld_tax="2")
        self.create_payment("3", kind=constants.INTEREST, when=date(2025, 4, 1))

        response = self.get(tab="payments", export="csv")

        self.assertIn('filename="payments.csv"', response["Content-Disposition"])
        header, *rows = self.rows(response)
        self.assertEqual(len(header), 13)
        self.assertEqual(
            rows[0],
            [
                "2025-03-01",
                "Dividend",
                "Acme",
                "ACME",
                "EUR",
                "8.00",
                "2.00",
                "10.00",
                "1",
                "8.00",
                "2.00",
                "10.00",
                "",
            ],
        )
        self.assertEqual(rows[1][1:4], ["Interest", "", ""])


class NavigationTestCase(AnalyticsTestCase):
    def test_linked_from_portfolios(self):
        response = self.client.get(reverse("investments:list"))

        self.assertContains(response, 'id="investmentAnalyticsLink"')
        self.assertContains(response, URL)
