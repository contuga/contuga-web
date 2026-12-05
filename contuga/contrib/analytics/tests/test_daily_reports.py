from datetime import timedelta
from decimal import Decimal
from unittest import mock

from dateutil.relativedelta import relativedelta
from django.test import TestCase
from django.utils import timezone

from contuga.mixins import TestMixin

from .. import utils
from ..constants import CATEGORIES, DAYS
from . import utils as test_utils


class DailyReportsTestCase(TestCase, TestMixin):
    def setUp(self):
        self.now = timezone.now().astimezone()
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency()
        self.account = self.create_account()

    def test_report_with_single_account(self):
        income = self.create_income(amount=Decimal("310")).amount

        expenditure = self.create_expenditure(amount=Decimal("100")).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(user=self.account.owner, report_unit=DAYS)

        reports = test_utils.create_empty_reports(last_date=self.now, report_unit=DAYS)
        reports.append(
            {
                "day": self.now.day,
                "month": self.now.month,
                "year": self.now.year,
                "income": income,
                "expenditures": expenditure,
                "balance": income - expenditure,
            }
        )

        expected_result = [
            {
                "pk": self.account.pk,
                "name": self.account.name,
                "currency": {
                    "name": self.account.currency.name,
                    "code": self.account.currency.code,
                },
                "reports": reports,
            }
        ]

        self.assertListEqual(result, expected_result)

    def test_report_with_multiple_accounts(self):
        first_account_income = self.create_income(amount=Decimal("310.40")).amount

        first_account_expenditure = self.create_expenditure(
            amount=Decimal("100.50")
        ).amount

        second_account = self.create_account(name="Second account name")

        second_account_income = self.create_income(
            account=second_account, amount=Decimal("1034.44")
        ).amount

        second_account_expenditure = self.create_expenditure(
            account=second_account, amount=Decimal("833.25")
        ).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(user=self.account.owner, report_unit=DAYS)

        first_account_reports = test_utils.create_empty_reports(
            last_date=self.now, report_unit=DAYS
        )
        second_account_reports = first_account_reports.copy()

        first_account_reports.append(
            {
                "day": self.now.day,
                "month": self.now.month,
                "year": self.now.year,
                "income": first_account_income,
                "expenditures": first_account_expenditure,
                "balance": first_account_income - first_account_expenditure,
            }
        )

        second_account_reports.append(
            {
                "day": self.now.day,
                "month": self.now.month,
                "year": self.now.year,
                "income": second_account_income,
                "expenditures": second_account_expenditure,
                "balance": second_account_income - second_account_expenditure,
            }
        )

        expected_result = [
            {
                "pk": self.account.pk,
                "name": self.account.name,
                "currency": {
                    "name": self.account.currency.name,
                    "code": self.account.currency.code,
                },
                "reports": first_account_reports,
            },
            {
                "pk": second_account.pk,
                "name": second_account.name,
                "currency": {
                    "name": second_account.currency.name,
                    "code": second_account.currency.code,
                },
                "reports": second_account_reports,
            },
        ]

        self.assertListEqual(result, expected_result)

    def test_report_with_no_income(self):
        expenditure = self.create_expenditure(amount=Decimal("100.50")).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(user=self.account.owner, report_unit=DAYS)

        reports = test_utils.create_empty_reports(last_date=self.now, report_unit=DAYS)
        reports.append(
            {
                "day": self.now.day,
                "month": self.now.month,
                "year": self.now.year,
                "income": 0,
                "expenditures": expenditure,
                "balance": -expenditure,
            }
        )

        expected_result = [
            {
                "pk": self.account.pk,
                "name": self.account.name,
                "currency": {
                    "name": self.account.currency.name,
                    "code": self.account.currency.code,
                },
                "reports": reports,
            }
        ]

        self.assertListEqual(result, expected_result)

    def test_report_with_no_expenditures(self):
        income = self.create_income(amount=Decimal("310.40")).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(user=self.account.owner, report_unit=DAYS)

        reports = test_utils.create_empty_reports(last_date=self.now, report_unit=DAYS)
        reports.append(
            {
                "day": self.now.day,
                "month": self.now.month,
                "year": self.now.year,
                "income": income,
                "expenditures": 0,
                "balance": income,
            }
        )

        expected_result = [
            {
                "pk": self.account.pk,
                "name": self.account.name,
                "currency": {
                    "name": self.account.currency.name,
                    "code": self.account.currency.code,
                },
                "reports": reports,
            }
        ]

        self.assertListEqual(result, expected_result)

    def test_report_with_multiple_income_and_expenditures(self):
        first_income = self.create_income(amount=Decimal("310.40")).amount

        second_income = self.create_income(amount=Decimal("310.40")).amount

        first_expenditure = self.create_expenditure(amount=Decimal("100.50")).amount

        second_expenditure = self.create_expenditure(amount=Decimal("100.50")).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(user=self.account.owner, report_unit=DAYS)

        reports = test_utils.create_empty_reports(last_date=self.now, report_unit=DAYS)
        reports.append(
            {
                "day": self.now.day,
                "month": self.now.month,
                "year": self.now.year,
                "income": first_income + second_income,
                "expenditures": first_expenditure + second_expenditure,
                "balance": first_income
                + second_income
                - first_expenditure
                - second_expenditure,
            }
        )

        expected_result = [
            {
                "pk": self.account.pk,
                "name": self.account.name,
                "currency": {
                    "name": self.account.currency.name,
                    "code": self.account.currency.code,
                },
                "reports": reports,
            }
        ]
        self.assertListEqual(result, expected_result)

    def test_accounts_without_transactions_in_the_range_are_listed(self):
        self.create_income(
            amount=Decimal("50"), date=self.now.date() - relativedelta(months=2)
        )
        empty_account = self.create_account(name="Empty account")

        with self.assertNumQueries(2):
            result = utils.generate_reports(user=self.account.owner, report_unit=DAYS)

        flat_reports = test_utils.create_empty_reports(
            last_date=self.now, report_unit=DAYS
        )
        for report in flat_reports:
            report["balance"] = Decimal("50")
        flat_reports.append(
            {
                "day": self.now.day,
                "month": self.now.month,
                "year": self.now.year,
                "income": 0,
                "expenditures": 0,
                "balance": Decimal("50"),
            }
        )

        empty_reports = test_utils.create_empty_reports(
            last_date=self.now, report_unit=DAYS
        )
        empty_reports.append(
            {
                "day": self.now.day,
                "month": self.now.month,
                "year": self.now.year,
                "income": 0,
                "expenditures": 0,
                "balance": Decimal("0"),
            }
        )

        self.assertListEqual(
            result,
            [
                {
                    "pk": self.account.pk,
                    "name": self.account.name,
                    "currency": {
                        "name": self.currency.name,
                        "code": self.currency.code,
                    },
                    "reports": flat_reports,
                },
                {
                    "pk": empty_account.pk,
                    "name": empty_account.name,
                    "currency": {
                        "name": self.currency.name,
                        "code": self.currency.code,
                    },
                    "reports": empty_reports,
                },
            ],
        )

    def test_inactive_accounts_are_not_listed(self):
        self.create_income(amount=Decimal("310"))
        self.account.is_active = False
        self.account.save()

        self.assertListEqual(
            utils.generate_reports(user=self.account.owner, report_unit=DAYS), []
        )

    def test_reports_for_multiple_months(self):
        income_today = self.create_income(amount=Decimal("310.15")).amount

        expenditure_today = self.create_expenditure(amount=Decimal("100.10")).amount

        yesterday = self.now - relativedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = yesterday
            income_yesterday = self.create_income(amount=Decimal("412.20")).amount

            expenditure_yesterday = self.create_expenditure(
                amount=Decimal("111.50")
            ).amount

        two_days_ago = self.now - relativedelta(days=2)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = two_days_ago
            income_two_days_ago = self.create_income(amount=Decimal("65.43")).amount

            expenditure_two_days_ago = self.create_expenditure(
                amount=Decimal("11.32")
            ).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(user=self.account.owner, report_unit=DAYS)

        reports = []
        days = (self.now - (self.now - relativedelta(months=1))).days
        for count in reversed(range(3, days + 1)):
            date = self.now - relativedelta(days=count)
            reports.append(
                {
                    "day": date.day,
                    "month": date.month,
                    "year": date.year,
                    "income": 0,
                    "expenditures": 0,
                    "balance": 0,
                }
            )

        report_two_days_ago = {
            "day": two_days_ago.day,
            "month": two_days_ago.month,
            "year": two_days_ago.year,
            "income": income_two_days_ago,
            "expenditures": expenditure_two_days_ago,
            "balance": income_two_days_ago - expenditure_two_days_ago,
        }

        report_yesterday = {
            "day": yesterday.day,
            "month": yesterday.month,
            "year": yesterday.year,
            "income": income_yesterday,
            "expenditures": expenditure_yesterday,
            "balance": report_two_days_ago["balance"]
            + income_yesterday
            - expenditure_yesterday,
        }

        report_today = {
            "day": self.now.day,
            "month": self.now.month,
            "year": self.now.year,
            "income": income_today,
            "expenditures": expenditure_today,
            "balance": report_yesterday["balance"] + income_today - expenditure_today,
        }

        reports.extend([report_two_days_ago, report_yesterday, report_today])

        expected_result = [
            {
                "pk": self.account.pk,
                "name": self.account.name,
                "currency": {
                    "name": self.account.currency.name,
                    "code": self.account.currency.code,
                },
                "reports": reports,
            }
        ]

        self.assertListEqual(result, expected_result)

    def test_reports_for_multiple_days_with_start_date(self):
        income_today = self.create_income(amount=Decimal("310.15")).amount

        expenditure_today = self.create_expenditure(amount=Decimal("100.10")).amount

        yesterday = self.now - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = yesterday
            income_yesterday = self.create_income(amount=Decimal("412.20")).amount

            expenditure_yesterday = self.create_expenditure(
                amount=Decimal("111.50")
            ).amount

        two_days_ago = self.now - timedelta(days=2)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = two_days_ago
            income_two_days_ago = self.create_income(amount=Decimal("65.43")).amount

            expenditure_two_days_ago = self.create_expenditure(
                amount=Decimal("11.32")
            ).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(
                user=self.account.owner, start_date=yesterday, report_unit=DAYS
            )

        starting_balance = income_two_days_ago - expenditure_two_days_ago

        report_yesterday = {
            "day": yesterday.day,
            "month": yesterday.month,
            "year": yesterday.year,
            "income": income_yesterday,
            "expenditures": expenditure_yesterday,
            "balance": starting_balance + income_yesterday - expenditure_yesterday,
        }

        report_today = {
            "day": self.now.day,
            "month": self.now.month,
            "year": self.now.year,
            "income": income_today,
            "expenditures": expenditure_today,
            "balance": report_yesterday["balance"] + income_today - expenditure_today,
        }

        reports = [report_yesterday, report_today]

        expected_result = [
            {
                "pk": self.account.pk,
                "name": self.account.name,
                "currency": {
                    "name": self.account.currency.name,
                    "code": self.account.currency.code,
                },
                "reports": reports,
            }
        ]

        self.assertListEqual(result, expected_result)

    def test_reports_for_multiple_days_with_end_date(self):
        self.create_income(amount=Decimal("310.15")).amount

        self.create_expenditure(amount=Decimal("100.10")).amount

        yesterday = self.now - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = yesterday
            income_yesterday = self.create_income(amount=Decimal("412.20")).amount

            expenditure_yesterday = self.create_expenditure(
                amount=Decimal("111.50")
            ).amount

        two_days_ago = self.now - timedelta(days=2)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = two_days_ago
            income_two_days_ago = self.create_income(amount=Decimal("65.43")).amount

            expenditure_two_days_ago = self.create_expenditure(
                amount=Decimal("11.32")
            ).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(
                user=self.account.owner, end_date=yesterday, report_unit=DAYS
            )

        reports = []
        days = (self.now - (self.now - relativedelta(months=1))).days

        for count in reversed(range(3, days + 1)):
            date = self.now - relativedelta(days=count)
            reports.append(
                {
                    "day": date.day,
                    "month": date.month,
                    "year": date.year,
                    "income": 0,
                    "expenditures": 0,
                    "balance": 0,
                }
            )

        report_two_days_ago = {
            "day": two_days_ago.day,
            "month": two_days_ago.month,
            "year": two_days_ago.year,
            "income": income_two_days_ago,
            "expenditures": expenditure_two_days_ago,
            "balance": income_two_days_ago - expenditure_two_days_ago,
        }

        report_yesterday = {
            "day": yesterday.day,
            "month": yesterday.month,
            "year": yesterday.year,
            "income": income_yesterday,
            "expenditures": expenditure_yesterday,
            "balance": report_two_days_ago["balance"]
            + income_yesterday
            - expenditure_yesterday,
        }

        reports.extend([report_two_days_ago, report_yesterday])

        expected_result = [
            {
                "pk": self.account.pk,
                "name": self.account.name,
                "currency": {
                    "name": self.account.currency.name,
                    "code": self.account.currency.code,
                },
                "reports": reports,
            }
        ]

        self.assertListEqual(result, expected_result)

    def test_reports_for_multiple_days_with_start_and_end_date(self):
        self.create_income(amount=Decimal("310.15")).amount
        self.create_expenditure(amount=Decimal("100.10")).amount

        yesterday = self.now - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = yesterday
            income_yesterday = self.create_income(amount=Decimal("412.20")).amount

            expenditure_yesterday = self.create_expenditure(
                amount=Decimal("111.50")
            ).amount

        two_days_ago = self.now - timedelta(days=2)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = two_days_ago
            income_two_days_ago = self.create_income(amount=Decimal("65.43")).amount

            expenditure_two_days_ago = self.create_expenditure(
                amount=Decimal("11.32")
            ).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(
                user=self.account.owner,
                start_date=yesterday,
                end_date=yesterday,
                report_unit=DAYS,
            )

        starting_balance = income_two_days_ago - expenditure_two_days_ago

        report_yesterday = {
            "day": yesterday.day,
            "month": yesterday.month,
            "year": yesterday.year,
            "income": income_yesterday,
            "expenditures": expenditure_yesterday,
            "balance": starting_balance + income_yesterday - expenditure_yesterday,
        }

        reports = [report_yesterday]

        expected_result = [
            {
                "pk": self.account.pk,
                "name": self.account.name,
                "currency": {
                    "name": self.account.currency.name,
                    "code": self.account.currency.code,
                },
                "reports": reports,
            }
        ]

        self.assertListEqual(result, expected_result)

    def test_report_for_specific_category(self):
        category = self.create_category()

        income = self.create_income(amount=Decimal("310"), category=category).amount

        self.create_income(amount=Decimal("310.40")).amount

        expenditure = self.create_expenditure(
            amount=Decimal("100"), category=category
        ).amount

        self.create_expenditure(amount=Decimal("100.50")).amount

        with self.assertNumQueries(1):
            result = utils.generate_reports(
                user=self.account.owner,
                report_unit=DAYS,
                grouping=CATEGORIES,
                category=category,
            )

        reports = test_utils.create_empty_reports(
            last_date=self.now, report_unit=DAYS, hasBalance=False
        )
        reports.append(
            {
                "day": self.now.day,
                "month": self.now.month,
                "year": self.now.year,
                "income": income,
                "expenditures": expenditure,
            }
        )

        expected_result = [
            {
                "pk": category.pk,
                "name": category.name,
                "currency": {
                    "name": self.account.currency.name,
                    "code": self.account.currency.code,
                },
                "reports": reports,
            }
        ]

        self.assertListEqual(result, expected_result)

    def test_report_with_zero_balance(self):
        self.create_income(amount=Decimal("100"))
        self.create_expenditure(amount=Decimal("100"))

        result = utils.generate_reports(user=self.account.owner, report_unit=DAYS)

        reports = test_utils.create_empty_reports(last_date=self.now, report_unit=DAYS)
        reports.append(
            {
                "day": self.now.day,
                "month": self.now.month,
                "year": self.now.year,
                "income": Decimal("100"),
                "expenditures": Decimal("100"),
                "balance": Decimal("0"),
            }
        )

        self.assertListEqual(result[0]["reports"], reports)

    def test_report_with_zero_end_balance_and_earlier_non_zero_balance(self):
        yesterday = self.now.date() - timedelta(days=1)
        self.create_income(amount=Decimal("100"), date=yesterday)
        self.create_expenditure(amount=Decimal("100"))

        result = utils.generate_reports(user=self.account.owner, report_unit=DAYS)

        reports = test_utils.create_empty_reports(last_date=self.now, report_unit=DAYS)
        reports[-1].update({"income": Decimal("100"), "balance": Decimal("100")})
        reports.append(
            {
                "day": self.now.day,
                "month": self.now.month,
                "year": self.now.year,
                "income": Decimal("0"),
                "expenditures": Decimal("100"),
                "balance": Decimal("0"),
            }
        )

        self.assertListEqual(result[0]["reports"], reports)

    def test_transfers_move_balances_but_not_income_or_expenditures(self):
        savings = self.create_account(name="Savings")
        yesterday = self.now.date() - timedelta(days=1)
        self.create_income(amount=Decimal("300"), date=yesterday)
        test_utils.create_transfer(self.account, savings, Decimal("100"), yesterday)

        result = utils.generate_reports(user=self.account.owner, report_unit=DAYS)

        def expected_reports(yesterday_balance, income):
            reports = test_utils.create_empty_reports(
                last_date=self.now, report_unit=DAYS
            )
            reports[-1].update({"income": income, "balance": yesterday_balance})
            reports.append(
                {
                    "day": self.now.day,
                    "month": self.now.month,
                    "year": self.now.year,
                    "income": 0,
                    "expenditures": 0,
                    "balance": yesterday_balance,
                }
            )
            return reports

        self.assertEqual(
            [(account["name"], account["reports"]) for account in result],
            [
                (self.account.name, expected_reports(Decimal("200"), Decimal("300"))),
                (savings.name, expected_reports(Decimal("100"), Decimal("0"))),
            ],
        )
