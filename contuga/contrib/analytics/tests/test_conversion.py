from datetime import date
from decimal import Decimal

from django.test import TestCase

from contuga.contrib.currencies.models import ExchangeRate
from contuga.mixins import TestMixin

from ..utils.overview import generate_overview


class ConvertedOverviewTestCase(TestCase, TestMixin):
    start_date = date(2025, 7, 1)
    end_date = date(2025, 12, 5)

    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.dollar = self.create_currency(name="US Dollar", code="USD")
        self.yen = self.create_currency(name="Yen", code="JPY")
        self.euro_account = self.create_account(name="Euro", currency=self.euro)
        self.dollar_account = self.create_account(name="Dollar", currency=self.dollar)
        self.user.settings.base_currency = self.euro
        self.user.settings.save()

    def rate(self, from_currency, to_currency, rate, day=date(2025, 12, 1)):
        ExchangeRate.objects.create(
            author=self.user,
            from_currency=from_currency,
            to_currency=to_currency,
            rate=Decimal(rate),
            date=day,
        )

    def converted(self):
        return generate_overview(
            user=self.user, start_date=self.start_date, end_date=self.end_date
        )["converted"]

    def test_totals_and_net_worth_in_the_base_currency(self):
        self.rate(self.dollar, self.euro, "0.5")
        self.create_income(
            amount=Decimal("1000"), account=self.euro_account, date=date(2025, 9, 1)
        )
        self.create_expenditure(
            amount=Decimal("100"), account=self.dollar_account, date=date(2025, 9, 1)
        )
        self.create_income(
            amount=Decimal("400"), account=self.dollar_account, date=date(2025, 3, 1)
        )
        # Before both periods: only in the net worth.
        self.create_income(
            amount=Decimal("60"), account=self.euro_account, date=date(2024, 1, 1)
        )

        with self.assertNumQueries(8):
            converted = self.converted()

        self.assertEqual(
            converted,
            {
                "currency": {"code": "EUR", "name": "Euro"},
                "income": Decimal("1000.00"),
                "expenditures": Decimal("50.00"),
                "net": Decimal("950.00"),
                "savings_rate": Decimal("95.0"),
                "previous": {
                    "income": Decimal("200.00"),
                    "expenditures": Decimal("0.00"),
                    "net": Decimal("200.00"),
                    "savings_rate": Decimal("100.0"),
                },
                # 1060 EUR + (400 - 100) USD * 0.5
                "net_worth": Decimal("1210.00"),
                "missing_rates": [],
            },
        )

    def test_rates_after_the_end_date_and_other_currencies_are_ignored(self):
        self.rate(self.dollar, self.euro, "0.5", day=date(2025, 12, 6))
        yen_account = self.create_account(name="Yen", currency=self.yen)
        self.create_income(
            amount=Decimal("100"), account=self.dollar_account, date=date(2025, 9, 1)
        )
        self.create_income(
            amount=Decimal("7"), account=self.euro_account, date=date(2025, 9, 1)
        )
        self.create_income(
            amount=Decimal("1"), account=yen_account, date=date(2025, 9, 1)
        )

        converted = self.converted()

        self.assertEqual(converted["income"], Decimal("7.00"))
        self.assertEqual(converted["net_worth"], Decimal("7.00"))
        self.assertEqual(
            converted["missing_rates"],
            [{"code": "JPY", "name": "Yen"}, {"code": "USD", "name": "US Dollar"}],
        )

    def test_a_rate_entered_the_other_way_round_is_inverted(self):
        self.rate(self.euro, self.dollar, "2")
        self.create_income(
            amount=Decimal("100"), account=self.dollar_account, date=date(2025, 9, 1)
        )

        self.assertEqual(self.converted()["income"], Decimal("50.00"))

    def test_inactive_accounts_dont_count(self):
        self.rate(self.dollar, self.euro, "0.5")
        self.dollar_account.is_active = False
        self.dollar_account.save()
        self.create_income(
            amount=Decimal("10"), account=self.euro_account, date=date(2025, 9, 1)
        )

        converted = self.converted()

        self.assertIsNone(converted)

    def test_empty_without_a_base_currency(self):
        self.user.settings.base_currency = None
        self.user.settings.save()
        self.create_income(
            amount=Decimal("100"), account=self.dollar_account, date=date(2025, 9, 1)
        )

        self.assertIsNone(self.converted())

    def test_empty_when_everything_is_in_the_base_currency(self):
        self.dollar_account.delete()
        self.create_income(
            amount=Decimal("100"), account=self.euro_account, date=date(2025, 9, 1)
        )

        self.assertIsNone(self.converted())
