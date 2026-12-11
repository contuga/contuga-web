from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from contuga.contrib.analytics.utils import recurring
from contuga.contrib.budgets.models import Budget
from contuga.mixins import TestMixin

from ..forecast import build_forecast, due_dates
from ..summary import build_summary

TODAY = date(2026, 12, 10)


@mock.patch("django.utils.timezone.localdate", return_value=TODAY)
class ForecastTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Wallet", currency=self.euro)
        self.client.force_login(self.user)
        self.create_income(amount=Decimal("3000"), date=date(2026, 9, 1))

    def forecast(self):
        return build_summary(self.user)["forecast"]

    def euro_row(self):
        return self.forecast()["currencies"][0]

    def test_balance_minus_usual_spending(self, _):
        self.create_expenditure(amount=Decimal("450"), date=date(2026, 10, 1))
        self.create_expenditure(amount=Decimal("450"), date=date(2026, 11, 15))
        # Before the last 90 days: not in the average.
        self.create_expenditure(amount=Decimal("500"), date=date(2026, 9, 2))

        forecast = self.forecast()

        self.assertEqual(
            (forecast["month_end"], forecast["days_left"]), (date(2026, 12, 31), 21)
        )
        row = forecast["currencies"][0]
        self.assertEqual(row["balance"], Decimal("1600"))
        self.assertEqual(row["daily_spending"], Decimal("10.00"))
        self.assertEqual(row["usual_spending"], Decimal("210.00"))
        self.assertEqual(row["forecast"], Decimal("1390.00"))
        self.assertFalse(row["below_zero"])

    def test_recurring_payments_still_due(self, _):
        for month in (9, 10, 11):
            self.create_expenditure(
                amount=Decimal("15"), date=date(2026, month, 20), description="Netflix"
            )

        row = self.euro_row()

        self.assertEqual(
            [(p["description"], p["due_date"]) for p in row["payments"]],
            [("Netflix", date(2026, 12, 20))],
        )
        self.assertEqual(row["recurring"], Decimal("15"))
        # Counted once: not in the everyday spending as well.
        self.assertEqual(row["daily_spending"], Decimal("0.00"))
        self.assertEqual(row["forecast"], Decimal("2940"))

    def test_due_dates(self, _):
        weekly = {
            "frequency": recurring.WEEKLY,
            "next_date": date(2026, 12, 12),
        }
        late = {"frequency": recurring.MONTHLY, "next_date": date(2026, 12, 3)}
        long_gone = {"frequency": recurring.MONTHLY, "next_date": date(2026, 11, 28)}
        month_end = date(2026, 12, 31)

        self.assertEqual(
            due_dates(weekly, TODAY, month_end),
            [date(2026, 12, 12), date(2026, 12, 19), date(2026, 12, 26)],
        )
        self.assertEqual(due_dates(late, TODAY, month_end), [date(2026, 12, 3)])
        self.assertEqual(due_dates(long_gone, TODAY, month_end), [])

    def test_too_little_history(self, _):
        self.account.transactions.all().delete()
        self.create_income(amount=Decimal("100"), date=date(2026, 12, 1))
        self.create_expenditure(amount=Decimal("50"), date=date(2026, 12, 2))

        row = self.euro_row()

        self.assertIsNone(row["daily_spending"])
        self.assertEqual(row["forecast"], Decimal("50"))

    def test_below_zero(self, _):
        self.create_expenditure(amount=Decimal("2800"), date=date(2026, 11, 1))

        row = self.euro_row()

        self.assertTrue(row["below_zero"])

    def test_per_currency_and_only_active_accounts(self, _):
        lev = self.create_currency(name="Lev", code="BGN")
        self.create_account(name="Leva", currency=lev)
        closed = self.create_account(name="Closed", currency=self.euro, is_active=False)
        self.create_income(amount=Decimal("500"), account=closed)

        forecast = self.forecast()

        self.assertEqual(
            [row["currency"].code for row in forecast["currencies"]], ["BGN", "EUR"]
        )
        self.assertEqual(forecast["currencies"][1]["balance"], Decimal("3000"))

    def test_transfers_arent_spending(self, _):
        savings = self.create_account(name="Savings", currency=self.euro)
        self.client.post(
            reverse("transactions:internal_transfer_form"),
            {
                "from_account": self.account.pk,
                "to_account": savings.pk,
                "amount": "900",
                "date": "2026-11-01",
            },
        )

        row = self.euro_row()

        self.assertEqual(row["daily_spending"], Decimal("0.00"))
        self.assertEqual(row["forecast"], Decimal("3000"))

    def test_budgets_on_course_to_overspend(self, _):
        food = self.create_category(name="Food")
        fun = self.create_category(name="Fun")
        rent = self.create_category(name="Rent")
        for category, amount, spent in (
            (food, 100, 50),
            (fun, 100, 20),
            (rent, 100, 150),
        ):
            Budget.objects.create(
                author=self.user, category=category, currency=self.euro, amount=amount
            )
            self.create_expenditure(
                amount=Decimal(spent), category=category, date=date(2026, 12, 5)
            )

        budgets = self.forecast()["budgets"]

        self.assertEqual(
            [(b["category"]["name"], b["projected"]) for b in budgets],
            [("Food", Decimal("155.00"))],
        )

    def test_in_bulgarian(self, _):
        with translation.override("bg"):
            response = self.client.get(reverse("dashboard:index"))

        self.assertContains(response, "До 31 Декември")
        self.assertContains(response, "Предстоящите приходи не се отчитат.")

    def test_without_accounts(self, _):
        self.account.delete()

        self.assertEqual(build_forecast(self.user, TODAY, [], [])["currencies"], [])

    def test_on_the_dashboard(self, _):
        self.create_expenditure(amount=Decimal("2800"), date=date(2026, 11, 1))

        response = self.client.get(reverse("dashboard:index"))

        self.assertContains(response, 'id="forecast"')
        self.assertContains(response, "By 31 December")
        self.assertContains(response, "goes below zero")
        self.assertContains(response, "Income still to come isn't counted.")
