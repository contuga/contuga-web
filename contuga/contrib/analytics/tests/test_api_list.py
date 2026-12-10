from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from dateutil.relativedelta import relativedelta
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from contuga.contrib.budgets.models import Budget
from contuga.contrib.currencies.models import ExchangeRate
from contuga.mixins import TestMixin

from .. import constants, utils
from ..utils.overview import get_periods


class AnalyticsAPITestCase(APITestCase, TestMixin):
    def setUp(self):
        self.now = timezone.now().astimezone()
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency()
        self.account = self.create_account()

        token, created = Token.objects.get_or_create(user=self.user)
        self.client = APIClient(HTTP_AUTHORIZATION="Token " + token.key)

    def test_get_monthly_reports_requires_authentication(self):
        client = APIClient()

        response = client.get(reverse("analytics-list"), format="json")

        self.assertEqual(response.status_code, 403)

    def test_get_monthly_reports(self):
        self.create_income(amount=Decimal("310"))

        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics-list")
        response = self.client.get(url, format="json")

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert correct data is returned
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.MONTHS
        )

        expected_response = {
            "count": len(expected_reports),
            "next": None,
            "previous": None,
            "results": [
                {
                    "pk": str(item.get("pk")),
                    "name": item.get("name"),
                    "currency": item.get("currency"),
                    "reports": [
                        {
                            "month": report.get("month"),
                            "year": report.get("year"),
                            "income": f"{report.get('income'):.2f}",
                            "expenditures": f"{report.get('expenditures'):.2f}",
                            "balance": f"{report.get('balance'):.2f}",
                        }
                        for report in item["reports"]
                    ],
                }
                for item in expected_reports
            ],
        }
        self.assertDictEqual(response.json(), expected_response)

    def test_get_monthly_reports_with_start_date(self):
        self.create_income(amount=Decimal("310"))

        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics-list")
        date_string = self.now.strftime("%m/%d/%Y")
        response = self.client.get(url, {"start_date": date_string}, format="json")

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert correct data is returned
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.MONTHS, start_date=self.now
        )

        expected_response = {
            "count": len(expected_reports),
            "next": None,
            "previous": None,
            "results": [
                {
                    "pk": str(item.get("pk")),
                    "name": item.get("name"),
                    "currency": item.get("currency"),
                    "reports": [
                        {
                            "month": report.get("month"),
                            "year": report.get("year"),
                            "income": f"{report.get('income'):.2f}",
                            "expenditures": f"{report.get('expenditures'):.2f}",
                            "balance": f"{report.get('balance'):.2f}",
                        }
                        for report in item["reports"]
                    ],
                }
                for item in expected_reports
            ],
        }

        self.assertDictEqual(response.json(), expected_response)

    def test_get_monthly_reports_with_end_date(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        first_day_of_the_current_month = timezone.now().astimezone().replace(day=1)
        one_month_ago = first_day_of_the_current_month - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = one_month_ago
            self.create_income(amount=Decimal("412.20")).amount

            self.create_expenditure(amount=Decimal("111.50")).amount

        url = reverse("analytics-list")
        date_string = one_month_ago.strftime("%m/%d/%Y")
        response = self.client.get(url, {"end_date": date_string}, format="json")

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert correct data is returned
        expected_reports = utils.generate_reports(
            user=self.account.owner,
            report_unit=constants.MONTHS,
            end_date=one_month_ago.date(),
        )

        expected_response = {
            "count": len(expected_reports),
            "next": None,
            "previous": None,
            "results": [
                {
                    "pk": str(item.get("pk")),
                    "name": item.get("name"),
                    "currency": item.get("currency"),
                    "reports": [
                        {
                            "month": report.get("month"),
                            "year": report.get("year"),
                            "income": f"{report.get('income'):.2f}",
                            "expenditures": f"{report.get('expenditures'):.2f}",
                            "balance": f"{report.get('balance'):.2f}",
                        }
                        for report in item["reports"]
                    ],
                }
                for item in expected_reports
            ],
        }

        self.assertDictEqual(response.json(), expected_response)

    def test_get_monthly_reports_with_start_and_end_date(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        first_day_of_the_current_month = timezone.now().astimezone().replace(day=1)
        one_month_ago = first_day_of_the_current_month - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = one_month_ago
            self.create_income(amount=Decimal("412.20")).amount

            self.create_expenditure(amount=Decimal("111.50")).amount

        url = reverse("analytics-list")
        date_string = one_month_ago.strftime("%m/%d/%Y")
        response = self.client.get(
            url, {"start_date": date_string, "end_date": date_string}, format="json"
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert correct data is returned
        expected_reports = utils.generate_reports(
            user=self.account.owner,
            report_unit=constants.MONTHS,
            start_date=one_month_ago.date(),
            end_date=one_month_ago.date(),
        )

        expected_response = {
            "count": len(expected_reports),
            "next": None,
            "previous": None,
            "results": [
                {
                    "pk": str(item.get("pk")),
                    "name": item.get("name"),
                    "currency": item.get("currency"),
                    "reports": [
                        {
                            "month": report.get("month"),
                            "year": report.get("year"),
                            "income": f"{report.get('income'):.2f}",
                            "expenditures": f"{report.get('expenditures'):.2f}",
                            "balance": f"{report.get('balance'):.2f}",
                        }
                        for report in item["reports"]
                    ],
                }
                for item in expected_reports
            ],
        }

        self.assertDictEqual(response.json(), expected_response)

    def test_get_monthly_reports_with_category(self):
        category = self.create_category()

        self.create_income(amount=Decimal("310"), category=category)

        self.create_expenditure(amount=Decimal("100"), category=category)

        url = reverse("analytics-list")
        response = self.client.get(
            url,
            {"grouping": constants.CATEGORIES, "category": category.pk},
            format="json",
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert correct data is returned
        expected_reports = utils.generate_reports(
            user=self.account.owner,
            report_unit=constants.MONTHS,
            grouping=constants.CATEGORIES,
            category=category,
        )

        expected_response = {
            "count": len(expected_reports),
            "next": None,
            "previous": None,
            "results": [
                {
                    "pk": str(item.get("pk")),
                    "name": item.get("name"),
                    "currency": item.get("currency"),
                    "reports": [
                        {
                            "month": report.get("month"),
                            "year": report.get("year"),
                            "income": f"{report.get('income'):.2f}",
                            "expenditures": f"{report.get('expenditures'):.2f}",
                        }
                        for report in item["reports"]
                    ],
                }
                for item in expected_reports
            ],
        }
        self.assertDictEqual(response.json(), expected_response)

    def test_get_daily_reports(self):
        self.create_income(amount=Decimal("310"))

        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics-list")
        response = self.client.get(url, {"report_unit": constants.DAYS}, format="json")

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert correct data is returned
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.DAYS
        )

        expected_response = {
            "count": len(expected_reports),
            "next": None,
            "previous": None,
            "results": [
                {
                    "pk": str(item.get("pk")),
                    "name": item.get("name"),
                    "currency": item.get("currency"),
                    "reports": [
                        {
                            "day": report.get("day"),
                            "month": report.get("month"),
                            "year": report.get("year"),
                            "income": f"{report.get('income'):.2f}",
                            "expenditures": f"{report.get('expenditures'):.2f}",
                            "balance": f"{report.get('balance'):.2f}",
                        }
                        for report in item["reports"]
                    ],
                }
                for item in expected_reports
            ],
        }
        self.assertDictEqual(response.json(), expected_response)

    def test_get_daily_reports_with_start_date(self):
        self.create_income(amount=Decimal("310"))

        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics-list")
        date_string = self.now.strftime("%m/%d/%Y")
        response = self.client.get(
            url,
            {"report_unit": constants.DAYS, "start_date": date_string},
            format="json",
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert correct data is returned
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.DAYS, start_date=self.now
        )

        expected_response = {
            "count": len(expected_reports),
            "next": None,
            "previous": None,
            "results": [
                {
                    "pk": str(item.get("pk")),
                    "name": item.get("name"),
                    "currency": item.get("currency"),
                    "reports": [
                        {
                            "day": report.get("day"),
                            "month": report.get("month"),
                            "year": report.get("year"),
                            "income": f"{report.get('income'):.2f}",
                            "expenditures": f"{report.get('expenditures'):.2f}",
                            "balance": f"{report.get('balance'):.2f}",
                        }
                        for report in item["reports"]
                    ],
                }
                for item in expected_reports
            ],
        }

        self.assertDictEqual(response.json(), expected_response)

    def test_get_daily_reports_with_end_date(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        yesterday = self.now - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = yesterday
            self.create_income(amount=Decimal("412.20")).amount

            self.create_expenditure(amount=Decimal("111.50")).amount

        url = reverse("analytics-list")
        date_string = yesterday.strftime("%m/%d/%Y")
        response = self.client.get(
            url, {"report_unit": constants.DAYS, "end_date": date_string}, format="json"
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert correct data is returned
        expected_reports = utils.generate_reports(
            user=self.account.owner,
            report_unit=constants.DAYS,
            end_date=yesterday.date(),
        )

        expected_response = {
            "count": len(expected_reports),
            "next": None,
            "previous": None,
            "results": [
                {
                    "pk": str(item.get("pk")),
                    "name": item.get("name"),
                    "currency": item.get("currency"),
                    "reports": [
                        {
                            "day": report.get("day"),
                            "month": report.get("month"),
                            "year": report.get("year"),
                            "income": f"{report.get('income'):.2f}",
                            "expenditures": f"{report.get('expenditures'):.2f}",
                            "balance": f"{report.get('balance'):.2f}",
                        }
                        for report in item["reports"]
                    ],
                }
                for item in expected_reports
            ],
        }

        self.assertDictEqual(response.json(), expected_response)

    def test_get_daily_reports_with_start_and_end_date(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        yesterday = self.now - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = yesterday
            self.create_income(amount=Decimal("412.20")).amount

            self.create_expenditure(amount=Decimal("111.50")).amount

        url = reverse("analytics-list")
        date_string = yesterday.strftime("%m/%d/%Y")
        response = self.client.get(
            url,
            {
                "report_unit": constants.DAYS,
                "start_date": date_string,
                "end_date": date_string,
            },
            format="json",
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert correct data is returned
        expected_reports = utils.generate_reports(
            user=self.account.owner,
            report_unit=constants.DAYS,
            start_date=yesterday.date(),
            end_date=yesterday.date(),
        )

        expected_response = {
            "count": len(expected_reports),
            "next": None,
            "previous": None,
            "results": [
                {
                    "pk": str(item.get("pk")),
                    "name": item.get("name"),
                    "currency": item.get("currency"),
                    "reports": [
                        {
                            "day": report.get("day"),
                            "month": report.get("month"),
                            "year": report.get("year"),
                            "income": f"{report.get('income'):.2f}",
                            "expenditures": f"{report.get('expenditures'):.2f}",
                            "balance": f"{report.get('balance'):.2f}",
                        }
                        for report in item["reports"]
                    ],
                }
                for item in expected_reports
            ],
        }

        self.assertDictEqual(response.json(), expected_response)

    def test_get_daily_reports_with_category(self):
        category = self.create_category()

        self.create_income(amount=Decimal("310"), category=category)

        self.create_expenditure(amount=Decimal("100"), category=category)

        url = reverse("analytics-list")
        response = self.client.get(
            url,
            {
                "report_unit": constants.DAYS,
                "grouping": constants.CATEGORIES,
                "category": str(category.pk),
            },
            format="json",
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert correct data is returned
        expected_reports = utils.generate_reports(
            user=self.account.owner,
            report_unit=constants.DAYS,
            grouping=constants.CATEGORIES,
            category=category,
        )

        expected_response = {
            "count": len(expected_reports),
            "next": None,
            "previous": None,
            "results": [
                {
                    "pk": str(item.get("pk")),
                    "name": item.get("name"),
                    "currency": item.get("currency"),
                    "reports": [
                        {
                            "day": report.get("day"),
                            "month": report.get("month"),
                            "year": report.get("year"),
                            "income": f"{report.get('income'):.2f}",
                            "expenditures": f"{report.get('expenditures'):.2f}",
                        }
                        for report in item["reports"]
                    ],
                }
                for item in expected_reports
            ],
        }
        self.assertDictEqual(response.json(), expected_response)

    def test_unauthenticated_request(self):
        client = APIClient()
        url = reverse("analytics-list")
        response = client.get(url, format="json")

        self.assertEqual(response.status_code, 403)

    def test_cannot_see_other_users_reports(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        other_user = self.create_user(
            email="richard.roe@example.com", password="password"
        )
        other_currency = self.create_currency(name="Euro", code="EUR")
        other_account = self.create_account(
            name="Other account", owner=other_user, currency=other_currency
        )
        self.create_income(
            amount=Decimal("999"), account=other_account, author=other_user
        )

        url = reverse("analytics-list")
        response = self.client.get(url, format="json")

        self.assertEqual(response.status_code, 200)

        expected_reports = utils.generate_reports(user=self.user)

        self.assertEqual(response.json()["count"], len(expected_reports))
        for item in response.json()["results"]:
            self.assertNotEqual(item["pk"], str(other_account.pk))

    def test_get_empty_reports(self):
        self.account.is_active = False
        self.account.save()

        url = reverse("analytics-list")
        response = self.client.get(url, format="json")

        self.assertEqual(response.status_code, 200)

        expected_response = {
            "count": 0,
            "next": None,
            "previous": None,
            "results": [],
        }
        self.assertDictEqual(response.json(), expected_response)

    def test_get_monthly_reports_with_invalid_unit(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics-list")
        response = self.client.get(url, {"report_unit": "invalid"}, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(list(response.json()), ["report_unit"])

    def test_get_monthly_reports_with_invalid_start_date(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics-list")
        response = self.client.get(url, {"start_date": "invalid"}, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(list(response.json()), ["start_date"])

    def test_get_monthly_reports_with_start_date_before_2019(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics-list")
        response = self.client.get(url, {"start_date": "12/31/2018"}, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(list(response.json()), ["start_date"])

    def test_get_monthly_reports_with_end_date_before_2019(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics-list")
        response = self.client.get(url, {"end_date": "12/31/2018"}, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(list(response.json()), ["end_date"])

    def test_get_monthly_reports_with_end_date_in_the_future(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        tomorrow = timezone.now().astimezone() + timedelta(days=1)
        url = reverse("analytics-list")
        response = self.client.get(
            url, {"end_date": tomorrow.strftime("%m/%d/%Y")}, format="json"
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(list(response.json()), ["end_date"])

    def test_get_monthly_reports_with_start_date_after_end_date(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        today = timezone.now().astimezone().date()
        start_date = today
        end_date = today - timedelta(days=1)

        url = reverse("analytics-list")
        response = self.client.get(
            url,
            {
                "report_unit": constants.MONTHS,
                "start_date": start_date.strftime("%m/%d/%Y"),
                "end_date": end_date.strftime("%m/%d/%Y"),
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(list(response.json()), ["start_date"])

    def test_get_reports_with_other_users_category(self):
        other_user = self.create_user(
            email="richard.roe@example.com", password="password"
        )
        other_category = self.create_category(author=other_user)

        url = reverse("analytics-list")
        response = self.client.get(url, {"category": other_category.pk}, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(list(response.json()), ["category"])

    def test_schema_lists_all_filters(self):
        response = self.client.get(reverse("schema"), {"format": "json"})

        self.assertEqual(response.status_code, 200)
        operation = response.json()["paths"][reverse("analytics-list")]["get"]
        self.assertEqual(
            [parameter["name"] for parameter in operation["parameters"]],
            ["category", "end_date", "report_unit", "start_date"],
        )

        response_schema = operation["responses"]["200"]["content"]["application/json"]
        self.assertEqual(
            response_schema["schema"], {"$ref": "#/components/schemas/ReportsList"}
        )
        reports_list = response.json()["components"]["schemas"]["ReportsList"]
        self.assertEqual(
            list(reports_list["properties"]), ["count", "next", "previous", "results"]
        )

    def test_overview_requires_authentication(self):
        response = APIClient().get(reverse("analytics-overview"))

        self.assertEqual(response.status_code, 403)

    def test_overview(self):
        category = self.create_category(name="Food")
        self.create_income(amount=Decimal("1000"))
        expenditure = self.create_expenditure(
            amount=Decimal("250.50"), category=category
        )

        response = self.client.get(
            reverse("analytics-overview"), {"report_unit": constants.DAYS}
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        summary = data["currencies"][0]
        trends = summary.pop("category_trends")
        tags = summary.pop("tags")
        largest = summary.pop("largest_expenditures")
        budget_month = data.pop("budget_month")
        converted = data.pop("converted")
        budgets = summary.pop("budgets")

        today = timezone.localdate()
        month_ago = today - relativedelta(months=1)
        previous_end = month_ago - timedelta(days=1)
        self.assertDictEqual(
            data,
            {
                "report_unit": constants.DAYS,
                "period": {
                    "start_date": month_ago.isoformat(),
                    "end_date": today.isoformat(),
                },
                "previous_period": {
                    "start_date": (previous_end - (today - month_ago)).isoformat(),
                    "end_date": previous_end.isoformat(),
                },
                "currencies": [
                    {
                        "currency": {
                            "code": self.currency.code,
                            "name": self.currency.name,
                        },
                        "income": "1000.00",
                        "expenditures": "250.50",
                        "net": "749.50",
                        "savings_rate": "75.0",
                        "previous": {
                            "income": "0.00",
                            "expenditures": "0.00",
                            "net": "0.00",
                            "savings_rate": None,
                        },
                        "categories": [
                            {
                                "pk": str(category.pk),
                                "name": "Food",
                                "amount": "250.50",
                            }
                        ],
                    }
                ],
            },
        )
        self.assertEqual(trends["periods"][-1], today.isoformat())
        self.assertEqual(len(trends["periods"]), len(trends["other"]))
        self.assertEqual(trends["categories"][0]["name"], "Food")
        self.assertEqual(trends["categories"][0]["amounts"][-1], "250.50")
        self.assertEqual(tags, [])
        self.assertEqual(budget_month, today.replace(day=1).isoformat())
        self.assertEqual(budgets, [])
        self.assertIsNone(converted)
        self.assertEqual(
            largest,
            [
                {
                    "pk": str(expenditure.pk),
                    "date": today.isoformat(),
                    "amount": "250.50",
                    "description": expenditure.description,
                    "category": "Food",
                    "account": self.account.name,
                }
            ],
        )

    def test_overview_rejects_invalid_filters(self):
        response = self.client.get(
            reverse("analytics-overview"), {"start_date": "invalid"}
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(list(response.json()), ["start_date"])

    def test_schema_documents_the_overview(self):
        response = self.client.get(reverse("schema"), {"format": "json"})

        operation = response.json()["paths"][reverse("analytics-overview")]["get"]
        self.assertEqual(
            [parameter["name"] for parameter in operation["parameters"]],
            ["end_date", "report_unit", "start_date"],
        )
        self.assertEqual(
            operation["responses"]["200"]["content"]["application/json"]["schema"],
            {"$ref": "#/components/schemas/Overview"},
        )

    def test_overview_budgets(self):
        category = self.create_category(name="Food")
        budget = Budget.objects.create(
            author=self.user,
            category=category,
            currency=self.currency,
            amount=Decimal("100"),
        )
        self.create_expenditure(amount=Decimal("120"), category=category)

        response = self.client.get(reverse("analytics-overview"))

        self.assertEqual(
            response.json()["currencies"][0]["budgets"],
            [
                {
                    "pk": str(budget.pk),
                    "category": {"pk": str(category.pk), "name": "Food"},
                    "amount": "100.00",
                    "spent": "120.00",
                    "remaining": "-20.00",
                    "ratio": "120.0",
                    "status": "over",
                }
            ],
        )

    def test_overview_converted(self):
        euro = self.create_currency(name="Euro", code="EUR")
        euro_account = self.create_account(name="Euro", currency=euro)
        self.user.settings.base_currency = euro
        self.user.settings.save()
        ExchangeRate.objects.create(
            author=self.user,
            from_currency=euro,
            to_currency=self.currency,
            rate=Decimal("2"),
        )
        self.create_income(amount=Decimal("100"))
        self.create_expenditure(amount=Decimal("10"), account=euro_account)

        response = self.client.get(reverse("analytics-overview"))

        self.assertEqual(
            response.json()["converted"],
            {
                "currency": {"code": "EUR", "name": "Euro"},
                "income": "50.00",
                "expenditures": "10.00",
                "net": "40.00",
                "savings_rate": "80.0",
                "previous": {
                    "income": "0.00",
                    "expenditures": "0.00",
                    "net": "0.00",
                    "savings_rate": None,
                },
                "net_worth": "40.00",
                "net_worth_history": [
                    {"period": period.isoformat(), "amount": amount}
                    for period, amount in zip(
                        get_periods(
                            timezone.localdate() - relativedelta(months=5, day=1),
                            timezone.localdate(),
                            constants.MONTHS,
                        ),
                        ["0.00"] * 5 + ["40.00"],
                    )
                ],
                "missing_rates": [],
            },
        )

    def test_recurring_requires_authentication(self):
        response = APIClient().get(reverse("analytics-recurring"))

        self.assertEqual(response.status_code, 403)

    def test_recurring(self):
        end_date = date(2025, 12, 15)
        transactions = [
            self.create_expenditure(
                amount=Decimal("15.99"),
                description="Netflix",
                date=date(2025, month, 3),
            )
            for month in (9, 10, 11, 12)
        ]

        response = self.client.get(
            reverse("analytics-recurring"), {"end_date": end_date.strftime("%m/%d/%Y")}
        )

        self.assertEqual(response.status_code, 200)
        self.assertDictEqual(
            response.json(),
            {
                "start_date": "2024-11-15",
                "end_date": "2025-12-15",
                "payments": [
                    {
                        "description": "Netflix",
                        "category": None,
                        "currency": {
                            "code": self.currency.code,
                            "name": self.currency.name,
                        },
                        "frequency": "monthly",
                        "amount": "15.99",
                        "monthly_amount": "15.99",
                        "occurrences": 4,
                        "last_date": "2025-12-03",
                        "next_date": "2026-01-03",
                        "last_transaction": str(transactions[-1].pk),
                    }
                ],
                "totals": [
                    {
                        "currency": {
                            "code": self.currency.code,
                            "name": self.currency.name,
                        },
                        "monthly_amount": "15.99",
                    }
                ],
            },
        )

    def test_recurring_rejects_invalid_filters(self):
        response = self.client.get(
            reverse("analytics-recurring"), {"end_date": "invalid"}
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(list(response.json()), ["end_date"])

    def test_schema_documents_recurring(self):
        response = self.client.get(reverse("schema"), {"format": "json"})

        operation = response.json()["paths"][reverse("analytics-recurring")]["get"]
        self.assertEqual(
            [parameter["name"] for parameter in operation["parameters"]], ["end_date"]
        )
