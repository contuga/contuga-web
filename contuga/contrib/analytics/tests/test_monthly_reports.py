from datetime import timedelta
from decimal import Decimal
from unittest import mock

from dateutil.relativedelta import relativedelta
from django.test import TestCase
from django.utils import timezone

from contuga.mixins import TestMixin

from .. import constants, utils
from . import utils as test_utils


class MonthlyReportsTestCase(TestCase, TestMixin):
    def setUp(self):
        self.now = timezone.now().astimezone()
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency()
        self.account = self.create_account()

    def test_report_with_single_account(self):
        income = self.create_income(amount=Decimal("310")).amount

        expenditure = self.create_expenditure(amount=Decimal("100")).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(user=self.account.owner)

        reports = test_utils.create_empty_reports(last_date=self.now)
        reports.append(
            {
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

        second_account = self.create_account(name="Second Account Name")

        second_account_income = self.create_income(
            account=second_account, amount=Decimal("1034.44")
        ).amount

        second_account_expenditure = self.create_expenditure(
            account=second_account, amount=Decimal("833.25")
        ).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(user=self.account.owner)

        first_account_reports = test_utils.create_empty_reports(last_date=self.now)
        second_account_reports = first_account_reports.copy()

        first_account_reports.append(
            {
                "month": self.now.month,
                "year": self.now.year,
                "income": first_account_income,
                "expenditures": first_account_expenditure,
                "balance": first_account_income - first_account_expenditure,
            }
        )

        second_account_reports.append(
            {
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
                    "name": self.account.currency.name,
                    "code": self.account.currency.code,
                },
                "reports": second_account_reports,
            },
        ]
        self.maxDiff = None

        self.assertListEqual(result, expected_result)

    def test_report_with_no_income(self):
        expenditure = self.create_expenditure(amount=Decimal("100.50")).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(user=self.account.owner)

        reports = test_utils.create_empty_reports(last_date=self.now)
        reports.append(
            {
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
            result = utils.generate_reports(user=self.account.owner)

        reports = test_utils.create_empty_reports(last_date=self.now)
        reports.append(
            {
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
            result = utils.generate_reports(user=self.account.owner)

        reports = test_utils.create_empty_reports(last_date=self.now)
        reports.append(
            {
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
            amount=Decimal("50"), date=self.now.date() - relativedelta(months=7)
        )
        empty_account = self.create_account(name="Empty account")

        with self.assertNumQueries(2):
            result = utils.generate_reports(user=self.account.owner)

        flat_reports = test_utils.create_empty_reports(last_date=self.now)
        for report in flat_reports:
            report["balance"] = Decimal("50")
        flat_reports.append(
            {
                "month": self.now.month,
                "year": self.now.year,
                "income": 0,
                "expenditures": 0,
                "balance": Decimal("50"),
            }
        )

        empty_reports = test_utils.create_empty_reports(last_date=self.now)
        empty_reports.append(
            {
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

        self.assertListEqual(utils.generate_reports(user=self.account.owner), [])

    def test_reports_for_multiple_months(self):
        income_now = self.create_income(amount=Decimal("310.15")).amount

        expenditure_now = self.create_expenditure(amount=Decimal("100.10")).amount

        first_day_of_the_current_month = self.now.replace(day=1)
        one_month_ago = first_day_of_the_current_month - relativedelta(months=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            if self.now.day == 1:
                different_date_in_the_same_month = self.now.replace(day=10)
            else:
                different_date_in_the_same_month = first_day_of_the_current_month

            mocked_now.return_value = different_date_in_the_same_month

            income_first_day_of_current_month = self.create_income(
                amount=Decimal("20.25")
            ).amount

            expenditure_first_day_of_current_month = self.create_expenditure(
                amount=Decimal("32.50")
            ).amount

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = one_month_ago
            income_one_month_ago = self.create_income(amount=Decimal("412.20")).amount

            expenditure_one_month_ago = self.create_expenditure(
                amount=Decimal("111.50")
            ).amount

        two_months_ago = one_month_ago - relativedelta(months=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = two_months_ago
            income_two_months_ago = self.create_income(amount=Decimal("65.43")).amount

            expenditure_two_months_ago = self.create_expenditure(
                amount=Decimal("11.32")
            ).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(user=self.account.owner)

        reports = []
        for count in reversed(range(3, 6)):
            date = self.now - relativedelta(months=count)
            reports.append(
                {
                    "month": date.month,
                    "year": date.year,
                    "income": 0,
                    "expenditures": 0,
                    "balance": 0,
                }
            )

        income_current_month = income_now + income_first_day_of_current_month
        expenditure_current_month = (
            expenditure_now + expenditure_first_day_of_current_month
        )
        report_two_months_ago = {
            "month": two_months_ago.month,
            "year": two_months_ago.year,
            "income": income_two_months_ago,
            "expenditures": expenditure_two_months_ago,
            "balance": income_two_months_ago - expenditure_two_months_ago,
        }

        report_one_month_ago = {
            "month": one_month_ago.month,
            "year": one_month_ago.year,
            "income": income_one_month_ago,
            "expenditures": expenditure_one_month_ago,
            "balance": report_two_months_ago["balance"]
            + income_one_month_ago
            - expenditure_one_month_ago,
        }

        report_current_month = {
            "month": self.now.month,
            "year": self.now.year,
            "income": income_current_month,
            "expenditures": expenditure_current_month,
            "balance": report_one_month_ago["balance"]
            + income_current_month
            - expenditure_current_month,
        }

        reports.extend(
            [report_two_months_ago, report_one_month_ago, report_current_month]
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

    def test_reports_for_multiple_months_with_start_date(self):
        income_current_month = self.create_income(amount=Decimal("310.15")).amount

        expenditure_current_month = self.create_expenditure(
            amount=Decimal("100.10")
        ).amount

        first_day_of_the_current_month = self.now.replace(day=1)
        one_month_ago = first_day_of_the_current_month - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = one_month_ago
            income_one_month_ago = self.create_income(amount=Decimal("412.20")).amount

            expenditure_one_month_ago = self.create_expenditure(
                amount=Decimal("111.50")
            ).amount

        first_day_of_the_last_month = one_month_ago.replace(day=1)
        two_months_ago = first_day_of_the_last_month - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = two_months_ago
            income_two_months_ago = self.create_income(amount=Decimal("65.43")).amount

            expenditure_two_months_ago = self.create_expenditure(
                amount=Decimal("11.32")
            ).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(
                self.account.owner, first_day_of_the_last_month
            )

        starting_balance = income_two_months_ago - expenditure_two_months_ago

        report_one_month_ago = {
            "month": one_month_ago.month,
            "year": one_month_ago.year,
            "income": income_one_month_ago,
            "expenditures": expenditure_one_month_ago,
            "balance": starting_balance
            + income_one_month_ago
            - expenditure_one_month_ago,
        }

        report_current_month = {
            "month": self.now.month,
            "year": self.now.year,
            "income": income_current_month,
            "expenditures": expenditure_current_month,
            "balance": report_one_month_ago["balance"]
            + income_current_month
            - expenditure_current_month,
        }

        reports = [report_one_month_ago, report_current_month]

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

    def test_reports_for_multiple_months_with_end_date(self):
        self.create_income(amount=Decimal("310.15")).amount

        self.create_expenditure(amount=Decimal("100.10")).amount

        first_day_of_the_current_month = self.now.replace(day=1)
        one_month_ago = first_day_of_the_current_month - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = one_month_ago
            income_one_month_ago = self.create_income(amount=Decimal("412.20")).amount

            expenditure_one_month_ago = self.create_expenditure(
                amount=Decimal("111.50")
            ).amount

        first_day_of_the_last_month = one_month_ago.replace(day=1)
        two_months_ago = first_day_of_the_last_month - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = two_months_ago
            income_two_months_ago = self.create_income(amount=Decimal("65.43")).amount

            expenditure_two_months_ago = self.create_expenditure(
                amount=Decimal("11.32")
            ).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(
                user=self.account.owner, end_date=one_month_ago
            )

        reports = []
        for count in reversed(range(3, 6)):
            date = self.now - relativedelta(months=count)
            reports.append(
                {
                    "month": date.month,
                    "year": date.year,
                    "income": 0,
                    "expenditures": 0,
                    "balance": 0,
                }
            )

        report_two_months_ago = {
            "month": two_months_ago.month,
            "year": two_months_ago.year,
            "income": income_two_months_ago,
            "expenditures": expenditure_two_months_ago,
            "balance": income_two_months_ago - expenditure_two_months_ago,
        }

        report_one_month_ago = {
            "month": one_month_ago.month,
            "year": one_month_ago.year,
            "income": income_one_month_ago,
            "expenditures": expenditure_one_month_ago,
            "balance": report_two_months_ago["balance"]
            + income_one_month_ago
            - expenditure_one_month_ago,
        }

        reports.extend([report_two_months_ago, report_one_month_ago])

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

    def test_reports_for_multiple_months_with_start_and_end_date(self):
        self.create_income(amount=Decimal("310.15")).amount

        self.create_expenditure(amount=Decimal("100.10")).amount

        first_day_of_the_current_month = self.now.replace(day=1)
        one_month_ago = first_day_of_the_current_month - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = one_month_ago
            income_one_month_ago = self.create_income(amount=Decimal("412.20")).amount

            expenditure_one_month_ago = self.create_expenditure(
                amount=Decimal("111.50")
            ).amount

        first_day_of_the_last_month = one_month_ago.replace(day=1)
        two_months_ago = first_day_of_the_last_month - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = two_months_ago
            income_two_months_ago = self.create_income(amount=Decimal("65.43")).amount

            expenditure_two_months_ago = self.create_expenditure(
                amount=Decimal("11.32")
            ).amount

        with self.assertNumQueries(2):
            result = utils.generate_reports(
                user=self.account.owner,
                start_date=first_day_of_the_last_month,
                end_date=one_month_ago,
            )

        starting_balance = income_two_months_ago - expenditure_two_months_ago

        report_one_month_ago = {
            "month": one_month_ago.month,
            "year": one_month_ago.year,
            "income": income_one_month_ago,
            "expenditures": expenditure_one_month_ago,
            "balance": starting_balance
            + income_one_month_ago
            - expenditure_one_month_ago,
        }

        reports = [report_one_month_ago]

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

        income = self.create_income(amount=Decimal("310.40"), category=category).amount

        self.create_income(amount=Decimal("310.40")).amount

        expenditure = self.create_expenditure(
            amount=Decimal("100.50"), category=category
        ).amount

        self.create_expenditure(amount=Decimal("100.50")).amount

        with self.assertNumQueries(1):
            result = utils.generate_reports(
                user=self.account.owner,
                grouping=constants.CATEGORIES,
                category=category,
            )

        reports = test_utils.create_empty_reports(last_date=self.now, hasBalance=False)
        reports.append(
            {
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

    def test_report_for_specific_category_with_different_currencies(self):
        category = self.create_category()

        currency = self.create_currency(name="Euro", code="EUR")
        second_account = self.create_account(
            name="First EUR account", currency=currency
        )

        first_account_first_income = self.create_income(
            amount=Decimal("310.40"), category=category
        ).amount
        first_account_second_income = self.create_income(
            amount=Decimal("23.59"), category=category
        ).amount
        first_account_first_expenditure = self.create_expenditure(
            amount=Decimal("100.50"), category=category
        ).amount

        second_account_first_income = self.create_income(
            amount=Decimal("53.33"), category=category, account=second_account
        ).amount
        second_account_second_income = self.create_income(
            amount=Decimal("534.34"), category=category, account=second_account
        ).amount
        second_account_first_expenditure = self.create_expenditure(
            amount=Decimal("100.50"), category=category, account=second_account
        ).amount

        with self.assertNumQueries(1):
            result = utils.generate_reports(
                user=self.account.owner,
                grouping=constants.CATEGORIES,
                category=category,
            )

        first_currency_reports = test_utils.create_empty_reports(
            last_date=self.now, hasBalance=False
        )
        first_currency_reports.append(
            {
                "month": self.now.month,
                "year": self.now.year,
                "income": first_account_first_income + first_account_second_income,
                "expenditures": first_account_first_expenditure,
            }
        )

        second_currency_reports = test_utils.create_empty_reports(
            last_date=self.now, hasBalance=False
        )
        second_currency_reports.append(
            {
                "month": self.now.month,
                "year": self.now.year,
                "income": second_account_first_income + second_account_second_income,
                "expenditures": second_account_first_expenditure,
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
                "reports": first_currency_reports,
            },
            {
                "pk": category.pk,
                "name": category.name,
                "currency": {
                    "name": second_account.currency.name,
                    "code": second_account.currency.code,
                },
                "reports": second_currency_reports,
            },
        ]

        self.assertListEqual(result, expected_result)

    def test_reports_for_multiple_months_and_specific_category(self):
        category = self.create_category()

        income_now = self.create_income(
            amount=Decimal("310.15"), category=category
        ).amount

        expenditure_now = self.create_expenditure(
            amount=Decimal("100.10"), category=category
        ).amount

        first_day_of_the_current_month = self.now.replace(day=1)
        one_month_ago = first_day_of_the_current_month - relativedelta(months=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            if self.now.day == 1:
                different_date_in_the_same_month = self.now.replace(day=10)
            else:
                different_date_in_the_same_month = first_day_of_the_current_month

            mocked_now.return_value = different_date_in_the_same_month

            income_first_day_of_current_month = self.create_income(
                amount=Decimal("20.25"), category=category
            ).amount

            expenditure_first_day_of_current_month = self.create_expenditure(
                amount=Decimal("32.50"), category=category
            ).amount

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = one_month_ago
            income_one_month_ago = self.create_income(
                amount=Decimal("412.20"), category=category
            ).amount

            expenditure_one_month_ago = self.create_expenditure(
                amount=Decimal("111.50"), category=category
            ).amount

        two_months_ago = one_month_ago - relativedelta(months=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = two_months_ago
            income_two_months_ago = self.create_income(
                amount=Decimal("65.43"), category=category
            ).amount

            expenditure_two_months_ago = self.create_expenditure(
                amount=Decimal("11.32"), category=category
            ).amount

        with self.assertNumQueries(1):
            result = utils.generate_reports(
                user=self.account.owner,
                grouping=constants.CATEGORIES,
                category=category,
            )

        reports = []
        for count in reversed(range(3, 6)):
            date = self.now - relativedelta(months=count)
            reports.append(
                {"month": date.month, "year": date.year, "income": 0, "expenditures": 0}
            )

        income_current_month = income_now + income_first_day_of_current_month
        expenditure_current_month = (
            expenditure_now + expenditure_first_day_of_current_month
        )
        report_two_months_ago = {
            "month": two_months_ago.month,
            "year": two_months_ago.year,
            "income": income_two_months_ago,
            "expenditures": expenditure_two_months_ago,
        }

        report_one_month_ago = {
            "month": one_month_ago.month,
            "year": one_month_ago.year,
            "income": income_one_month_ago,
            "expenditures": expenditure_one_month_ago,
        }

        report_current_month = {
            "month": self.now.month,
            "year": self.now.year,
            "income": income_current_month,
            "expenditures": expenditure_current_month,
        }

        reports.extend(
            [report_two_months_ago, report_one_month_ago, report_current_month]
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

    def test_reports_for_multiple_months_and_specific_category_with_data_six_months_ago(
        self,
    ):
        category = self.create_category()

        income_now = self.create_income(
            amount=Decimal("310.15"), category=category
        ).amount

        expenditure_now = self.create_expenditure(
            amount=Decimal("100.10"), category=category
        ).amount

        # TODO: Remove hour
        first_day_of_the_current_month = self.now.replace(day=1, hour=10)
        one_month_ago = first_day_of_the_current_month - relativedelta(months=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            if self.now.day == 1:
                different_date_in_the_same_month = self.now.replace(day=10)
            else:
                different_date_in_the_same_month = first_day_of_the_current_month

            mocked_now.return_value = different_date_in_the_same_month

            income_first_day_of_current_month = self.create_income(
                amount=Decimal("20.25"), category=category
            ).amount

            expenditure_first_day_of_current_month = self.create_expenditure(
                amount=Decimal("32.50"), category=category
            ).amount

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = one_month_ago
            income_one_month_ago = self.create_income(
                amount=Decimal("412.20"), category=category
            ).amount

            expenditure_one_month_ago = self.create_expenditure(
                amount=Decimal("111.50"), category=category
            ).amount

        two_months_ago = one_month_ago - relativedelta(months=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = two_months_ago
            income_two_months_ago = self.create_income(
                amount=Decimal("65.43"), category=category
            ).amount

            expenditure_two_months_ago = self.create_expenditure(
                amount=Decimal("11.32"), category=category
            ).amount

        five_months_ago = one_month_ago - relativedelta(months=4)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = five_months_ago
            income_five_months_ago = self.create_income(
                amount=Decimal("10.30"), category=category
            ).amount

            expenditure_five_months_ago = self.create_expenditure(
                amount=Decimal("17.67"), category=category
            ).amount

        with self.assertNumQueries(1):
            result = utils.generate_reports(
                user=self.account.owner,
                grouping=constants.CATEGORIES,
                category=category,
            )

        report_five_months_ago = {
            "month": five_months_ago.month,
            "year": five_months_ago.year,
            "income": income_five_months_ago,
            "expenditures": expenditure_five_months_ago,
        }

        reports = [report_five_months_ago]
        for count in reversed(range(3, 5)):
            date = self.now - relativedelta(months=count)
            reports.append(
                {"month": date.month, "year": date.year, "income": 0, "expenditures": 0}
            )

        income_current_month = income_now + income_first_day_of_current_month
        expenditure_current_month = (
            expenditure_now + expenditure_first_day_of_current_month
        )
        report_two_months_ago = {
            "month": two_months_ago.month,
            "year": two_months_ago.year,
            "income": income_two_months_ago,
            "expenditures": expenditure_two_months_ago,
        }

        report_one_month_ago = {
            "month": one_month_ago.month,
            "year": one_month_ago.year,
            "income": income_one_month_ago,
            "expenditures": expenditure_one_month_ago,
        }

        report_current_month = {
            "month": self.now.month,
            "year": self.now.year,
            "income": income_current_month,
            "expenditures": expenditure_current_month,
        }

        reports.extend(
            [report_two_months_ago, report_one_month_ago, report_current_month]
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

        result = utils.generate_reports(user=self.account.owner)

        reports = test_utils.create_empty_reports(last_date=self.now)
        reports.append(
            {
                "month": self.now.month,
                "year": self.now.year,
                "income": Decimal("100"),
                "expenditures": Decimal("100"),
                "balance": Decimal("0"),
            }
        )

        self.assertListEqual(result[0]["reports"], reports)

    def test_report_with_zero_end_balance_and_earlier_non_zero_balance(self):
        last_month = self.now.date().replace(day=1) - timedelta(days=1)
        self.create_income(amount=Decimal("100"), date=last_month)
        self.create_expenditure(amount=Decimal("100"))

        result = utils.generate_reports(user=self.account.owner)

        reports = test_utils.create_empty_reports(last_date=self.now)
        reports[-1].update({"income": Decimal("100"), "balance": Decimal("100")})
        reports.append(
            {
                "month": self.now.month,
                "year": self.now.year,
                "income": Decimal("0"),
                "expenditures": Decimal("100"),
                "balance": Decimal("0"),
            }
        )

        self.assertListEqual(result[0]["reports"], reports)

    def test_report_counts_the_whole_first_month_for_a_mid_month_start_date(self):
        first_of_last_month = (
            self.now.date().replace(day=1) - timedelta(days=1)
        ).replace(day=1)
        self.create_income(amount=Decimal("100"), date=first_of_last_month)

        result = utils.generate_reports(
            user=self.account.owner,
            start_date=first_of_last_month + timedelta(days=14),
        )

        self.assertEqual(
            result[0]["reports"][0],
            {
                "month": first_of_last_month.month,
                "year": first_of_last_month.year,
                "income": Decimal("100"),
                "expenditures": Decimal("0"),
                "balance": Decimal("100"),
            },
        )

    def test_transfers_move_balances_but_not_income_or_expenditures(self):
        savings = self.create_account(name="Savings")
        last_month = self.now.date().replace(day=1) - timedelta(days=1)
        self.create_income(amount=Decimal("300"), date=last_month)
        test_utils.create_transfer(self.account, savings, Decimal("100"), last_month)

        result = utils.generate_reports(user=self.account.owner)

        def expected_reports(last_month_balance, income):
            reports = test_utils.create_empty_reports(last_date=self.now)
            reports[-1].update({"income": income, "balance": last_month_balance})
            reports.append(
                {
                    "month": self.now.month,
                    "year": self.now.year,
                    "income": 0,
                    "expenditures": 0,
                    "balance": last_month_balance,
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

    def test_category_reports_leave_out_transfers(self):
        category = self.create_category()
        savings = self.create_account(name="Savings")
        self.create_expenditure(amount=Decimal("40"), category=category)
        income = test_utils.create_transfer(self.account, savings, Decimal("100"))
        income.expenditure_counterpart.category = category
        income.expenditure_counterpart.save()

        result = utils.generate_reports(
            user=self.account.owner,
            grouping=constants.CATEGORIES,
            category=category,
        )

        self.assertEqual(result[0]["reports"][-1]["expenditures"], Decimal("40"))
