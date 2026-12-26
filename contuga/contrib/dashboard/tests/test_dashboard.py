from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from dateutil.relativedelta import relativedelta
from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from contuga.contrib.budgets.models import Budget
from contuga.contrib.currencies.models import ExchangeRate
from contuga.mixins import TestMixin

from ..summary import build_summary

TODAY = date(2026, 12, 10)


@mock.patch("django.utils.timezone.localdate", return_value=TODAY)
class DashboardTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Wallet", currency=self.euro)
        self.client.force_login(self.user)

    def get(self):
        return self.client.get(reverse("dashboard:index"))

    def test_requires_login(self, _):
        self.client.logout()

        self.assertEqual(self.get().status_code, 302)

    def test_empty(self, _):
        self.account.delete()

        response = self.get()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No transactions this month or last month yet.")
        self.assertContains(response, "No budgets yet.")
        self.assertContains(response, "No recurring payments due.")
        self.assertContains(response, "No transactions yet.")

    def test_month_to_date_against_the_same_days_last_month(self, _):
        self.create_income(amount=Decimal("1000"), date=date(2026, 12, 1))
        self.create_expenditure(amount=Decimal("300"), date=date(2026, 12, 10))
        self.create_expenditure(amount=Decimal("200"), date=date(2026, 11, 10))
        # After the same day last month: not compared.
        self.create_expenditure(amount=Decimal("999"), date=date(2026, 11, 11))

        summary = build_summary(self.user)

        self.assertEqual(
            summary["month"]["period"],
            {"start_date": date(2026, 12, 1), "end_date": TODAY},
        )
        euro = summary["month"]["currencies"][0]
        self.assertEqual(euro["expenditures"], Decimal("300"))
        self.assertEqual(euro["previous"]["expenditures"], Decimal("200"))
        self.assertContains(self.get(), "300.00 EUR")

    def test_net_worth_in_the_base_currency(self, _):
        self.user.settings.base_currency = self.euro
        self.user.settings.save()
        dollar = self.create_currency(name="US Dollar", code="USD")
        dollars = self.create_account(name="Dollars", currency=dollar)
        ExchangeRate.objects.create(
            author=self.user, from_currency=dollar, to_currency=self.euro, rate=2
        )
        self.create_income(amount=Decimal("100"), date=date(2026, 8, 1))
        self.create_income(
            amount=Decimal("10"), account=dollars, date=date(2026, 12, 1)
        )

        summary = build_summary(self.user)

        net_worth = summary["net_worth"]
        self.assertEqual(net_worth["net_worth"], Decimal("120.00"))
        self.assertEqual(
            [point["amount"] for point in net_worth["net_worth_history"]],
            # July to December; the euro income is from August.
            [Decimal(amount) for amount in ("0", "100", "100", "100", "100", "120")],
        )
        self.assertIsNone(summary["balances"])
        self.assertContains(self.get(), 'id="net-worth-history"')

    def test_net_worth_with_one_currency(self, _):
        self.user.settings.base_currency = self.euro
        self.user.settings.save()
        self.create_income(amount=Decimal("100"), date=date(2026, 12, 1))

        self.assertEqual(
            build_summary(self.user)["net_worth"]["net_worth"], Decimal("100.00")
        )

    def test_balances_without_a_base_currency(self, _):
        self.create_income(amount=Decimal("100"), date=date(2025, 1, 1))

        summary = build_summary(self.user)

        self.assertIsNone(summary["net_worth"])
        self.assertEqual(
            [(row["currency"]["code"], row["balance"]) for row in summary["balances"]],
            [("EUR", Decimal("100"))],
        )
        self.assertContains(self.get(), "Choose a base currency")

    def test_budgets_most_spent_first(self, _):
        food = self.create_category(name="Food")
        rent = self.create_category(name="Rent")
        Budget.objects.create(
            author=self.user, category=food, currency=self.euro, amount=100
        )
        Budget.objects.create(
            author=self.user, category=rent, currency=self.euro, amount=100
        )
        self.create_expenditure(amount=Decimal("90"), category=rent, date=TODAY)
        self.create_expenditure(amount=Decimal("10"), category=food, date=TODAY)

        budgets = build_summary(self.user)["budgets"]

        self.assertEqual([b["category"]["name"] for b in budgets], ["Rent", "Food"])

    def test_recurring_payments_due_within_seven_days(self, _):
        for months in (3, 2, 1, 0):
            self.create_expenditure(
                amount=Decimal("9.99"),
                description="Music",
                date=date(2026, 11, 15) - relativedelta(months=months),
            )
            self.create_expenditure(
                amount=Decimal("50"),
                description="Gym",
                date=date(2026, 11, 28) - relativedelta(months=months),
            )

        due = build_summary(self.user)["due"]

        # Music is due on 15 December, Gym only on 28 December.
        self.assertEqual(
            [(p["description"], p["next_date"]) for p in due],
            [("Music", date(2026, 12, 15))],
        )

    def test_recent_transactions(self, _):
        transactions = [
            self.create_expenditure(
                amount=Decimal(amount), date=TODAY - timedelta(days=amount)
            )
            for amount in range(1, 8)
        ]

        recent = build_summary(self.user)["recent"]

        self.assertEqual(recent, transactions[:5])

    def test_query_count(self, _):
        self.user.settings.base_currency = self.euro
        self.user.settings.save()
        self.create_income(amount=Decimal("100"), date=TODAY)

        # Month totals; settings and balances for the month, which stops
        # there because everything is in euros; settings, balances and rates
        # for the trend; budgets; recurring payments; recent transactions;
        # goals; for the forecast, accounts, first dates and spending; holdings for
        # both balances.
        with self.assertNumQueries(15):
            build_summary(self.user)

    def test_in_bulgarian(self, _):
        # override() restores the language that LocaleMiddleware switches to.
        with translation.override("bg"):
            response = self.get()

        self.assertContains(response, "Табло")
        self.assertContains(response, "Предстоящи през следващите 7 дни")

    def test_linked_in_the_navigation(self, _):
        response = self.client.get(reverse("transactions:list"))

        self.assertContains(response, reverse("dashboard:index"))

    def test_home_redirects_logged_in_users_here(self, _):
        response = self.client.get("/", follow=False)
        response = self.client.get(response["Location"])

        self.assertRedirects(response, reverse("dashboard:index"))

    def test_home_shows_the_public_page_to_visitors(self, _):
        self.client.logout()

        response = self.client.get(reverse("pages:redirect"))

        self.assertRedirects(response, reverse("pages:home"))
