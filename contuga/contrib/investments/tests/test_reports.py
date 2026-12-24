from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase, TestCase

from contuga.contrib.currencies.models import ExchangeRate
from contuga.mixins import TestMixin

from .. import constants, reports
from ..reports import Filters, Report
from .utils import InvestmentsMixin

TODAY = date(2025, 12, 31)


class PeriodsTestCase(SimpleTestCase):
    def test_starts_and_labels(self):
        day = date(2025, 8, 17)
        cases = [
            (reports.DAYS, date(2025, 8, 17), "2025-08-17"),
            (reports.MONTHS, date(2025, 8, 1), "2025-08"),
            (reports.QUARTERS, date(2025, 7, 1), "2025 Q3"),
            (reports.YEARS, date(2025, 1, 1), "2025"),
        ]
        for unit, start, label in cases:
            with self.subTest(unit):
                self.assertEqual(reports.period_start(day, unit), start)
                self.assertEqual(reports.period_label(start, unit), label)

    def test_every_period_between_so_gaps_show(self):
        self.assertEqual(
            reports.get_periods(date(2024, 11, 20), date(2025, 2, 3), reports.QUARTERS),
            [date(2024, 10, 1), date(2025, 1, 1)],
        )
        self.assertEqual(
            len(
                reports.get_periods(date(2025, 1, 31), date(2025, 3, 1), reports.MONTHS)
            ),
            3,
        )

    def test_a_limit_on_periods(self):
        periods = reports.get_periods(date(2000, 1, 1), date(2025, 1, 1), reports.DAYS)

        self.assertEqual(len(periods), reports.MAX_PERIODS)


class ReportTestCase(TestCase, TestMixin, InvestmentsMixin):
    def setUp(self):
        self.user = self.create_user()
        self.euro = self.currency = self.create_currency(name="Euro", code="EUR")
        self.dollar = self.create_currency(name="Dollar", code="USD")
        self.user.settings.base_currency = self.euro
        self.user.settings.save()
        self.portfolio = self.create_portfolio()
        self.acme = self.create_instrument(sector=constants.INFORMATION_TECHNOLOGY)
        self.fund = self.create_instrument("FUND", "Fund", "USD")

    def rate(self, value, day=date(2025, 1, 1)):
        ExchangeRate.objects.create(
            author=self.user,
            from_currency=self.dollar,
            to_currency=self.euro,
            rate=Decimal(value),
            date=day,
        )

    def report(self, **filters):
        return Report(self.user, Filters(**filters), today=TODAY)

    def buy(self, value, day, **kwargs):
        kwargs.setdefault("instrument", self.acme)
        return self.create_trade(value=value, when=day, **kwargs)

    def sell(self, value, day, **kwargs):
        kwargs.setdefault("instrument", self.acme)
        return self.create_trade(value=value, when=day, side=constants.SELL, **kwargs)


class ActivityTestCase(ReportTestCase):
    def test_bought_and_sold_per_period_in_the_base_currency(self):
        self.rate("0.5")
        self.buy("100", date(2025, 1, 5), quantity="10")
        self.buy("40", date(2025, 1, 20), quantity="4")
        self.buy("200", date(2025, 3, 2), instrument=self.fund, currency_code="USD")
        self.sell("30", date(2025, 3, 9), quantity="2")

        activity = self.report().activity()

        self.assertEqual(activity["labels"], ["2025-01", "2025-02", "2025-03"])
        self.assertEqual(
            activity["bought"], [Decimal("140.00"), Decimal("0.00"), Decimal("100.00")]
        )
        self.assertEqual(
            activity["sold"], [Decimal("0.00"), Decimal("0.00"), Decimal("30.00")]
        )
        self.assertEqual(activity["buys"], [2, 0, 1])
        self.assertEqual(activity["sells"], [0, 0, 1])

    def test_the_dates_asked_for_set_the_periods(self):
        self.buy("100", date(2025, 2, 5))

        activity = self.report(
            start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31),
            unit=reports.QUARTERS,
        ).activity()

        self.assertEqual(
            activity["labels"], ["2025 Q1", "2025 Q2", "2025 Q3", "2025 Q4"]
        )
        self.assertEqual(activity["buys"], [1, 0, 0, 0])

    def test_without_a_rate_an_amount_is_left_out_and_reported(self):
        self.buy("200", date(2025, 3, 2), instrument=self.fund, currency_code="USD")

        report = self.report()

        self.assertEqual(report.activity()["bought"], [Decimal("0.00")])
        self.assertEqual(report.missing_rates, ["USD"])

    def test_someone_elses_trades_dont_count(self):
        other = self.create_user(email="jane@example.com")
        theirs = self.create_portfolio(owner=other)
        self.create_trade(
            "100",
            portfolio=theirs,
            instrument=self.create_instrument(owner=other),
        )

        self.assertEqual(self.report().trades, [])


class FiltersTestCase(ReportTestCase):
    def setUp(self):
        super().setUp()
        self.rate("1")
        self.old = self.buy("100", date(2024, 12, 30), quantity="10")
        self.new = self.buy("50", date(2025, 1, 2), quantity="5")
        self.dollars = self.buy(
            "10", date(2025, 1, 3), instrument=self.fund, currency_code="USD"
        )
        self.other_portfolio = self.create_portfolio(name="Other")
        self.elsewhere = self.buy("5", date(2025, 1, 4), portfolio=self.other_portfolio)

    def pks(self, **filters):
        return {trade.pk for trade in self.report(**filters).trades}

    def test_dates(self):
        self.assertEqual(
            self.pks(start_date=date(2025, 1, 1), end_date=date(2025, 1, 3)),
            {self.new.pk, self.dollars.pk},
        )

    def test_portfolio_and_instrument(self):
        self.assertEqual(self.pks(portfolio=self.other_portfolio), {self.elsewhere.pk})
        self.assertEqual(self.pks(instrument=self.fund), {self.dollars.pk})

    def test_sector(self):
        self.assertEqual(
            self.pks(sector=constants.INFORMATION_TECHNOLOGY),
            {self.old.pk, self.new.pk, self.elsewhere.pk},
        )
        self.assertEqual(self.pks(sector=reports.NO_SECTOR), {self.dollars.pk})

    def test_tag(self):
        tag = self.create_tag(name="Income")
        self.fund.tags.add(tag)

        self.assertEqual(self.pks(tag=tag), {self.dollars.pk})

    def test_held_or_not(self):
        self.create_holding(instrument=self.fund)

        self.assertEqual(self.pks(held=True), {self.dollars.pk})
        self.assertEqual(
            self.pks(held=False), {self.old.pk, self.new.pk, self.elsewhere.pk}
        )

    def test_results_use_the_history_before_the_dates(self):
        sale = self.sell("90", date(2025, 2, 1), quantity="5")

        report = self.report(start_date=date(2025, 2, 1))

        # 150 for 15 shares, of which 5 sold for 90.
        self.assertEqual([trade.pk for trade in report.trades], [sale.pk])
        self.assertEqual(report.trades[0].result, Decimal("40.00"))

    def test_the_portfolios_currency_without_a_base_currency(self):
        self.user.settings.base_currency = None
        self.user.settings.save()
        self.portfolio.currency = self.dollar
        self.portfolio.save()

        report = self.report(portfolio=self.portfolio)

        self.assertEqual(report.currency_code, "USD")


class IncomeTestCase(ReportTestCase):
    def test_dividends_by_instrument_and_interest(self):
        self.rate("0.5")
        self.create_payment("10", when=date(2025, 1, 5), instrument=self.acme)
        self.create_payment(
            "40", when=date(2025, 2, 5), instrument=self.fund, currency_code="USD"
        )
        self.create_payment("1.50", kind=constants.INTEREST, when=date(2025, 2, 1))

        income = self.report().income()

        self.assertEqual(income["labels"], ["2025-01", "2025-02"])
        self.assertEqual(income["dividends"], [Decimal("10.00"), Decimal("20.00")])
        self.assertEqual(income["interest"], [Decimal("0.00"), Decimal("1.50")])
        self.assertEqual(
            [(row["label"], row["data"]) for row in income["by_instrument"]],
            [
                ("Fund", [Decimal("0.00"), Decimal("20.00")]),
                ("Acme", [Decimal("10.00"), Decimal("0.00")]),
                ("Interest", [Decimal("0.00"), Decimal("1.50")]),
            ],
        )

    def test_instrument_filters_leave_interest_out(self):
        self.create_payment("10", instrument=self.acme)
        self.create_payment("1.50", kind=constants.INTEREST)

        report = self.report(instrument=self.acme)

        self.assertEqual(
            [payment.amount for payment in report.payments], [Decimal("10")]
        )

    def test_payment_summary(self):
        self.create_payment("8.50", withheld_tax="1.50", instrument=self.acme)
        self.create_payment("5.00", instrument=self.acme)
        self.create_payment("2.00", withheld_tax="0", instrument=self.acme)
        self.create_payment("0.40", kind=constants.INTEREST)

        summary = self.report().payment_summary()

        self.assertEqual(summary["dividends"], Decimal("15.50"))
        self.assertEqual(summary["interest"], Decimal("0.40"))
        self.assertEqual(summary["withheld"], Decimal("1.50"))
        self.assertEqual(summary["gross"], Decimal("17.00"))
        self.assertEqual(summary["untaxed"], Decimal("7.00"))
        self.assertEqual(summary["count"], 3)
        self.assertEqual(summary["instruments"], 1)
        self.assertEqual(summary["per_instrument"], Decimal("15.50"))
        # 1.50 of the 12.00 gross whose tax is known.
        self.assertEqual(summary["withheld_rate"], Decimal("12.5"))
        self.assertIsNone(summary["tax_due"])

    def test_dividend_tax_due_less_what_was_withheld(self):
        self.user.settings.dividend_tax_rate = Decimal("5")
        self.user.settings.save()
        # 5% of 10.00 is 0.50, more than the 0.30 withheld.
        self.create_payment("9.70", withheld_tax="0.30", instrument=self.acme)
        # 5% of 10.00, less 1.50 withheld: nothing.
        self.create_payment("8.50", withheld_tax="1.50", instrument=self.acme)
        self.create_payment("20.00", instrument=self.acme)
        self.create_payment("3.00", kind=constants.INTEREST)

        report = self.report()

        self.assertEqual(
            [row["tax_due"] for row in report.payment_rows()],
            [Decimal("0.2000"), Decimal("0"), Decimal("1.0000"), None],
        )
        self.assertEqual(report.payment_summary()["tax_due"], Decimal("1.2"))
        self.assertEqual(report.payment_report()["totals"]["tax_due"], Decimal("1.2"))


class SharesTestCase(ReportTestCase):
    def test_bought_and_received_by_instrument_and_sector(self):
        self.rate("0.5")
        self.buy("100", date(2025, 1, 5))
        self.buy("300", date(2025, 1, 6), instrument=self.fund, currency_code="USD")
        self.sell("50", date(2025, 1, 7), quantity="0.5")
        self.create_payment("4", instrument=self.acme)

        shares = self.report().shares()

        self.assertEqual(
            shares["bought_by_instrument"],
            [
                {"label": "Fund", "value": Decimal("150.00")},
                {"label": "Acme", "value": Decimal("100.00")},
            ],
        )
        self.assertEqual(
            [row["label"] for row in shares["bought_by_sector"]],
            ["No sector", "Information technology"],
        )
        self.assertEqual(
            shares["received_by_instrument"],
            [{"label": "Acme", "value": Decimal("4.00")}],
        )
        self.assertEqual(
            shares["dividends_by_sector"],
            [{"label": "Information technology", "value": Decimal("4.00")}],
        )

    def test_allocation_of_what_is_held(self):
        self.rate("0.5", day=TODAY)
        self.create_holding(
            quantity="2", average="40", current="50", instrument=self.acme
        )
        self.create_holding(
            quantity="1", average="300", current="400", instrument=self.fund
        )
        third = self.create_instrument(
            "THIRD", "Third", sector=constants.INFORMATION_TECHNOLOGY
        )
        self.create_holding(quantity="1", average="10", current="20", instrument=third)

        allocation = self.report().allocation()

        self.assertEqual(
            allocation["by_instrument"],
            [
                {"label": "Fund", "value": Decimal("200.00")},
                {"label": "Acme", "value": Decimal("100.00")},
                {"label": "Third", "value": Decimal("20.00")},
            ],
        )
        self.assertEqual(
            allocation["by_sector"],
            [
                {"label": "No sector", "value": Decimal("200.00")},
                {"label": "Information technology", "value": Decimal("120.00")},
            ],
        )
        self.assertEqual(
            allocation["cost_by_instrument"][0],
            {"label": "Fund", "value": Decimal("150.00")},
        )
        self.assertEqual(
            allocation["instruments_by_sector"],
            [
                {"label": "Information technology", "value": Decimal("2.00")},
                {"label": "No sector", "value": Decimal("1.00")},
            ],
        )

    def test_what_has_no_rate_is_left_out(self):
        self.create_holding(quantity="1", current="50", instrument=self.acme)
        self.create_holding(quantity="1", current="400", instrument=self.fund)
        self.buy("300", date(2025, 1, 6), instrument=self.fund, currency_code="USD")
        self.create_payment("4", instrument=self.fund, currency_code="USD")

        allocation = self.report().allocation()
        shares = self.report().shares()

        self.assertEqual(
            allocation["by_instrument"], [{"label": "Acme", "value": Decimal("50.00")}]
        )
        self.assertEqual(
            allocation["instruments_by_sector"],
            [
                {"label": "Information technology", "value": Decimal("1.00")},
                {"label": "No sector", "value": Decimal("1.00")},
            ],
        )
        self.assertEqual(shares["bought_by_instrument"], [])
        self.assertEqual(shares["received_by_instrument"], [])


class TradeSummaryTestCase(ReportTestCase):
    def test_results_and_counts(self):
        self.rate("0.5")
        self.buy("100", date(2025, 1, 1), quantity="10", fees="0.20")
        self.sell("80", date(2025, 1, 2), quantity="5")
        self.buy("100", date(2025, 1, 1), instrument=self.fund, currency_code="USD")
        self.sell(
            "60",
            date(2025, 1, 3),
            instrument=self.fund,
            currency_code="USD",
            realised="-40",
        )

        summary = self.report().trade_summary()

        self.assertEqual(summary["bought"], Decimal("150.0"))
        self.assertEqual(summary["sold"], Decimal("110.0"))
        self.assertEqual(summary["profit"], Decimal("30.00"))
        self.assertEqual(summary["loss"], Decimal("-20.0"))
        self.assertEqual(summary["result"], Decimal("10.00"))
        self.assertEqual(summary["fees"], Decimal("0.20"))
        self.assertEqual((summary["buys"], summary["sells"]), (2, 2))
        self.assertEqual(summary["instruments"], 2)
        self.assertIsNone(summary["single"])
        self.assertIsNone(summary["tax_due"])

    def test_tax_due_on_the_net_profit(self):
        self.user.settings.sale_tax_rate = Decimal("10")
        self.user.settings.save()
        self.buy("100", date(2025, 1, 1), quantity="10")
        self.sell("80", date(2025, 1, 2), quantity="5")

        self.assertEqual(self.report().trade_summary()["tax_due"], Decimal("3"))

    def test_no_tax_on_a_loss(self):
        self.user.settings.sale_tax_rate = Decimal("10")
        self.user.settings.save()
        self.buy("100", date(2025, 1, 1), quantity="10")
        self.sell("10", date(2025, 1, 2), quantity="5")

        self.assertEqual(self.report().trade_summary()["tax_due"], 0)

    def test_average_prices_for_one_instrument(self):
        self.buy("100", date(2025, 1, 1), quantity="10", price="10")
        self.buy("60", date(2025, 1, 1), quantity="5", price="12")
        self.sell("39", date(2025, 1, 2), quantity="3", price="13")

        single = self.report().trade_summary()["single"]

        self.assertEqual(single["instrument"], self.acme)
        self.assertEqual(single["bought_units"], Decimal("15"))
        self.assertEqual(single["sold_units"], Decimal("3"))
        self.assertEqual(single["average_buy_price"], Decimal("160") / 15)
        self.assertEqual(single["average_sell_price"], Decimal("13"))


class SalesReportTestCase(ReportTestCase):
    def test_each_sale_at_the_rate_of_its_day(self):
        self.rate("0.5", day=date(2025, 1, 1))
        self.rate("0.6", day=date(2025, 2, 1))
        self.buy("100", date(2025, 1, 1), instrument=self.fund, currency_code="USD")
        sale = self.sell(
            "150",
            date(2025, 2, 10),
            instrument=self.fund,
            currency_code="USD",
            quantity="1",
        )
        self.buy("100", date(2025, 1, 1), quantity="10")
        self.sell("20", date(2025, 1, 2), quantity="5")

        sales = self.report().sales()

        rows = sales["rows"]
        self.assertEqual(
            [row["date"] for row in rows], [date(2025, 1, 2), date(2025, 2, 10)]
        )
        dollars = rows[1]
        self.assertEqual(dollars["trade"], sale)
        self.assertEqual(dollars["rate"], Decimal("0.6"))
        self.assertEqual(dollars["cost"], Decimal("100.00"))
        self.assertEqual(dollars["result"], Decimal("50.00"))
        self.assertEqual(dollars["converted_proceeds"], Decimal("90.00"))
        self.assertEqual(dollars["converted_result"], Decimal("30.00"))
        self.assertEqual(rows[0]["converted_result"], Decimal("-30.00"))
        totals = sales["totals"]
        self.assertEqual(totals["profit"], Decimal("30.00"))
        self.assertEqual(totals["loss"], Decimal("-30.00"))
        self.assertEqual(totals["result"], Decimal("0.00"))
        self.assertEqual(totals["proceeds"], Decimal("110.00"))

    def test_no_rate_before_the_first_one_published(self):
        self.rate("0.6", day=date(2025, 2, 1))
        self.buy("100", date(2025, 1, 1), instrument=self.fund, currency_code="USD")
        self.sell("150", date(2025, 1, 10), instrument=self.fund, currency_code="USD")

        report = self.report()
        sales = report.sales()

        self.assertIsNone(sales["rows"][0]["rate"])
        self.assertIsNone(sales["rows"][0]["converted_result"])
        self.assertEqual(sales["totals"]["unknown"], 1)
        self.assertEqual(report.missing_rates, ["USD"])

    def test_payment_report_rows(self):
        self.rate("0.5")
        self.create_payment(
            "8.50",
            withheld_tax="1.50",
            instrument=self.fund,
            currency_code="USD",
            when=date(2025, 3, 1),
        )

        report = self.report().payment_report()

        row = report["rows"][0]
        self.assertEqual(row["gross"], Decimal("10.00"))
        self.assertEqual(row["converted_amount"], Decimal("4.25"))
        self.assertEqual(row["converted_withheld"], Decimal("0.75"))
        self.assertEqual(row["converted_gross"], Decimal("5.00"))
        self.assertEqual(report["totals"]["amount"], Decimal("4.25"))
        self.assertIsNone(report["totals"]["tax_due"])
