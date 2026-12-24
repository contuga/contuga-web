import csv
import io
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from dateutil.relativedelta import relativedelta
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.html import json_script
from django.utils.translation import gettext_lazy as _

from contuga.contrib.budgets.models import Budget
from contuga.contrib.currencies.models import ExchangeRate
from contuga.mixins import TestMixin

from .. import constants, utils, views


class AnalyticsTestCase(TestCase, TestMixin):
    def setUp(self):
        self.maxDiff = None
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.client.force_login(self.user)

    def test_get_monthly_reports_without_query_params(self):
        self.create_income(amount=Decimal("310"))

        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics:list")
        response = self.client.get(
            url, {"tab": "accounts", "tab": "accounts"}, follow=True
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.MONTHS
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        unit_field = form.fields["report_unit"]
        self.assertEqual(unit_field.initial, constants.MONTHS)

    def test_get_monthly_reports_with_unit(self):
        self.create_income(amount=Decimal("310"))

        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics:list")
        response = self.client.get(
            url, {"tab": "accounts", "report_unit": constants.MONTHS}, follow=True
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.MONTHS
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertEqual(
            form.cleaned_data,
            {
                "category": None,
                "report_unit": constants.MONTHS,
                "start_date": None,
                "end_date": None,
            },
        )

    def test_get_monthly_reports_with_invalid_unit(self):
        self.create_income(amount=Decimal("310"))

        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics:list")
        response = self.client.get(
            url, {"tab": "accounts", "report_unit": "INVALID_REPORT_UNIT"}, follow=True
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(user=self.account.owner)
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is invalid
        form = response.context.get("form")
        self.assertFalse(form.is_valid())

    def test_get_monthly_reports_with_start_date(self):
        self.create_income(amount=Decimal("310"))

        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics:list")
        today = timezone.now().astimezone().date()
        date_string = today.strftime("%m/%d/%Y")
        response = self.client.get(
            url, {"tab": "accounts", "start_date": date_string}, follow=True
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.MONTHS, start_date=today
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertEqual(
            form.cleaned_data,
            {
                "category": None,
                "report_unit": constants.MONTHS,
                "start_date": today,
                "end_date": None,
            },
        )

    def test_get_monthly_reports_with_invalid_start_date(self):
        self.create_income(amount=Decimal("310"))

        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics:list")
        response = self.client.get(
            url, {"tab": "accounts", "start_date": "INVALID_START_DATE"}, follow=True
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.MONTHS
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors, {"start_date": [_("Enter a valid date.")]})

    def test_get_monthly_reports_with_start_date_before_2019(self):
        self.create_income(amount=Decimal("310"))

        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics:list")
        response = self.client.get(
            url,
            {"tab": "accounts", "start_date": date(year=2018, month=12, day=31)},
            follow=True,
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.MONTHS
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors, {"start_date": [_("The start date cannot be before 2019.")]}
        )

    def test_get_monthly_reports_with_end_date(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        first_day_of_the_current_month = timezone.now().astimezone().replace(day=1)
        one_month_ago = first_day_of_the_current_month - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = one_month_ago
            self.create_income(amount=Decimal("412.20")).amount

            self.create_expenditure(amount=Decimal("111.50")).amount

        url = reverse("analytics:list")
        date_string = one_month_ago.strftime("%m/%d/%Y")
        response = self.client.get(
            url, {"tab": "accounts", "end_date": date_string}, follow=True
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner,
            report_unit=constants.MONTHS,
            end_date=one_month_ago.date(),
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertEqual(
            form.cleaned_data,
            {
                "category": None,
                "report_unit": constants.MONTHS,
                "start_date": None,
                "end_date": one_month_ago.date(),
            },
        )

    def test_get_monthly_reports_with_end_date_before_2019(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics:list")
        response = self.client.get(
            url,
            {"tab": "accounts", "end_date": date(year=2018, month=12, day=31)},
            follow=True,
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.MONTHS
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors, {"end_date": [_("The end date cannot be before 2019.")]}
        )

    def test_get_monthly_reports_with_end_date_in_the_future(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        tomorow = timezone.now().astimezone() + timedelta(days=1)

        date_string = tomorow.strftime("%m/%d/%Y")
        url = reverse("analytics:list")
        response = self.client.get(
            url, {"tab": "accounts", "end_date": date_string}, follow=True
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.MONTHS
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors, {"end_date": [_("The end date cannot be in the future.")]}
        )

    def test_get_monthly_reports_with_start_date_after_end_date(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        today = timezone.now().astimezone().date()
        start_date = today
        end_date = today - timedelta(days=1)

        response = self.client.get(
            reverse("analytics:list"),
            {
                "tab": "accounts",
                "report_unit": constants.MONTHS,
                "start_date": start_date.strftime("%m/%d/%Y"),
                "end_date": end_date.strftime("%m/%d/%Y"),
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)

        expected_reports = utils.generate_reports(user=self.account.owner)
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        form = response.context.get("form")
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors,
            {"start_date": [_("The start date cannot be after the end date.")]},
        )

    def test_get_monthly_reports_with_start_and_end_date(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        first_day_of_the_current_month = timezone.now().astimezone().replace(day=1)
        one_month_ago = first_day_of_the_current_month - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = one_month_ago
            self.create_income(amount=Decimal("412.20")).amount

            self.create_expenditure(amount=Decimal("111.50")).amount

        url = reverse("analytics:list")
        date_string = one_month_ago.strftime("%m/%d/%Y")
        response = self.client.get(
            url,
            {"tab": "accounts", "start_date": date_string, "end_date": date_string},
            follow=True,
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner,
            report_unit=constants.MONTHS,
            start_date=one_month_ago.date(),
            end_date=one_month_ago.date(),
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertEqual(
            form.cleaned_data,
            {
                "category": None,
                "report_unit": constants.MONTHS,
                "start_date": one_month_ago.date(),
                "end_date": one_month_ago.date(),
            },
        )

    def test_get_monthly_reports_with_category(self):
        category = self.create_category()

        self.create_income(amount=Decimal("310"), category=category)

        self.create_expenditure(amount=Decimal("100"), category=category)

        url = reverse("analytics:list")
        response = self.client.get(
            url, {"tab": "accounts", "category": category.pk}, follow=True
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner, grouping=constants.CATEGORIES, category=category
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertEqual(
            form.cleaned_data,
            {
                "category": category,
                "report_unit": constants.MONTHS,
                "start_date": None,
                "end_date": None,
            },
        )

    def test_get_daily_reports(self):
        self.create_income(amount=Decimal("310"))

        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics:list")
        response = self.client.get(
            url, {"tab": "accounts", "report_unit": constants.DAYS}, follow=True
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.DAYS
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertEqual(
            form.cleaned_data,
            {
                "category": None,
                "report_unit": constants.DAYS,
                "start_date": None,
                "end_date": None,
            },
        )

    def test_get_daily_reports_with_start_date(self):
        self.create_income(amount=Decimal("310"))

        self.create_expenditure(amount=Decimal("100"))

        url = reverse("analytics:list")
        today = timezone.now().astimezone().date()
        date_string = today.strftime("%m/%d/%Y")
        response = self.client.get(
            url,
            {
                "tab": "accounts",
                "report_unit": constants.DAYS,
                "start_date": date_string,
            },
            follow=True,
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner, report_unit=constants.DAYS, start_date=today
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertEqual(
            form.cleaned_data,
            {
                "category": None,
                "report_unit": constants.DAYS,
                "start_date": today,
                "end_date": None,
            },
        )

    def test_get_daily_reports_with_end_date(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        yesterday = timezone.now().astimezone() - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = yesterday
            self.create_income(amount=Decimal("412.20")).amount

            self.create_expenditure(amount=Decimal("111.50")).amount

        url = reverse("analytics:list")
        date_string = yesterday.strftime("%m/%d/%Y")
        response = self.client.get(
            url,
            {"tab": "accounts", "report_unit": constants.DAYS, "end_date": date_string},
            follow=True,
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner,
            report_unit=constants.DAYS,
            end_date=yesterday.date(),
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertEqual(
            form.cleaned_data,
            {
                "category": None,
                "report_unit": constants.DAYS,
                "start_date": None,
                "end_date": yesterday.date(),
            },
        )

    def test_get_daily_reports_with_start_and_end_date(self):
        self.create_income(amount=Decimal("310"))
        self.create_expenditure(amount=Decimal("100"))

        yesterday = timezone.now().astimezone() - timedelta(days=1)

        with mock.patch("django.utils.timezone.now") as mocked_now:
            mocked_now.return_value = yesterday
            self.create_income(amount=Decimal("412.20")).amount

            self.create_expenditure(amount=Decimal("111.50")).amount

        url = reverse("analytics:list")
        date_string = yesterday.strftime("%m/%d/%Y")
        response = self.client.get(
            url,
            {
                "tab": "accounts",
                "report_unit": constants.DAYS,
                "start_date": date_string,
                "end_date": date_string,
            },
            follow=True,
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner,
            report_unit=constants.DAYS,
            start_date=yesterday.date(),
            end_date=yesterday.date(),
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertEqual(
            form.cleaned_data,
            {
                "category": None,
                "report_unit": constants.DAYS,
                "start_date": yesterday.date(),
                "end_date": yesterday.date(),
            },
        )

    def test_get_daily_reports_with_category(self):
        category = self.create_category()

        self.create_income(amount=Decimal("310"), category=category)

        self.create_expenditure(amount=Decimal("100"), category=category)

        url = reverse("analytics:list")
        response = self.client.get(
            url,
            {"tab": "accounts", "category": category.pk, "report_unit": constants.DAYS},
            follow=True,
        )

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert reports are correct
        expected_reports = utils.generate_reports(
            user=self.account.owner,
            grouping=constants.CATEGORIES,
            report_unit=constants.DAYS,
            category=category,
        )
        expected_json = json_script(expected_reports, "reports-data")

        self.assertEqual(response.context["reports"], expected_reports)
        self.assertContains(response=response, text=expected_json)

        # Assert form is correct
        form = response.context.get("form")
        self.assertEqual(
            form.cleaned_data,
            {
                "category": category,
                "report_unit": constants.DAYS,
                "start_date": None,
                "end_date": None,
            },
        )

    def test_account_name_cannot_break_out_of_the_script(self):
        name = "</script><script>alert(1)</script>"
        account = self.create_account(name=name)
        self.create_income(amount=Decimal("310"), account=account)

        response = self.client.get(reverse("analytics:list"), {"tab": "accounts"})

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, name)
        self.assertContains(response, "\\u003C/script\\u003E")

    def test_overview_is_shown_without_a_category(self):
        self.create_income(amount=Decimal("1000"))
        self.create_expenditure(amount=Decimal("250"))

        response = self.client.get(reverse("analytics:list"))

        expected_overview = utils.generate_overview(
            self.user, sections=views.TAB_SECTIONS[views.OVERVIEW_TAB]
        )
        expected_overview["currencies"][0]["total_balance"] = None
        self.assertEqual(response.context["overview"], expected_overview)
        cards = response.context["overview_cards"][0]["cards"]
        self.assertEqual(
            [(card["label"], card["value"]) for card in cards],
            [
                ("Income", f"1,000.00 {self.currency.code}"),
                ("Expenditures", f"250.00 {self.currency.code}"),
                ("Net", f"750.00 {self.currency.code}"),
                ("Savings rate", "75.0%"),
            ],
        )
        self.assertContains(response, f"1,000.00 {self.currency.code}")
        self.assertContains(response, 'id="overview-data"')

    def test_overview_shows_budgets(self):
        category = self.create_category(name="Food")
        Budget.objects.create(
            author=self.user,
            category=category,
            currency=self.currency,
            amount=Decimal("100"),
        )
        self.create_expenditure(amount=Decimal("120"), category=category)

        response = self.client.get(reverse("analytics:list"))

        month = timezone.localdate().strftime("%B %Y")
        self.assertContains(response, f"Budgets for {month}")
        self.assertContains(response, f"Over by 20.00 {self.currency.code}")

    def test_the_category_filter_only_changes_the_accounts_tab(self):
        category = self.create_category()
        self.create_expenditure(amount=Decimal("250"), category=category)

        response = self.client.get(reverse("analytics:list"), {"category": category.pk})

        self.assertIn("overview", response.context)
        self.assertContains(response, "category-filter-note")

        response = self.client.get(
            reverse("analytics:list"), {"category": category.pk, "tab": "accounts"}
        )

        self.assertNotIn("overview", response.context)
        self.assertNotContains(response, "category-filter-note")
        self.assertEqual(
            response.context["reports"],
            utils.generate_reports(
                user=self.user, grouping=constants.CATEGORIES, category=category
            ),
        )

    def test_overview_is_hidden_without_transactions(self):
        response = self.client.get(reverse("analytics:list"))

        self.assertNotIn("overview", response.context)

    def test_overview_in_bulgarian(self):
        self.create_income(amount=Decimal("1000"))
        self.create_expenditure(amount=Decimal("250"))

        # override() restores the language that LocaleMiddleware switches to.
        with translation.override("bg"):
            overview = self.client.get(reverse("analytics:list"))
            spending = self.client.get(reverse("analytics:list"), {"tab": "spending"})

        self.assertContains(overview, "Обобщение")
        self.assertContains(overview, "Норма на спестяване")
        self.assertContains(spending, "Разходи по категории")
        self.assertContains(spending, ">Разходи</a>")
        self.assertContains(spending, "Без категория")


class OverviewCardsTestCase(TestCase):
    def summary(self, **values):
        summary = {
            "currency": {"code": "EUR", "name": "Euro"},
            "income": Decimal("1000"),
            "expenditures": Decimal("600"),
            "net": Decimal("400"),
            "savings_rate": Decimal("40.0"),
            "previous": {
                "income": Decimal("800"),
                "expenditures": Decimal("1000"),
                "net": Decimal("-200"),
                "savings_rate": Decimal("-25.0"),
            },
        }
        summary.update(values)
        return summary

    def test_changes_are_signed_and_coloured_by_whether_up_is_good(self):
        cards = views.overview_cards(self.summary())["cards"]

        self.assertEqual(
            [(card["value"], card["change"], card["tone"]) for card in cards],
            [
                ("1,000.00 EUR", "▲ +25.0%", "success"),
                ("600.00 EUR", "▼ -40.0%", "success"),
                ("400.00 EUR", "▲ +600.00 EUR", "success"),
                ("40.0%", "▲ +65.0 pp", "success"),
            ],
        )

    def test_more_spending_is_marked_as_bad(self):
        summary = self.summary(expenditures=Decimal("1500"))

        card = views.overview_cards(summary)["cards"][1]

        self.assertEqual((card["change"], card["tone"]), ("▲ +50.0%", "danger"))

    def test_no_change_without_a_previous_value(self):
        summary = self.summary(savings_rate=None)
        summary["previous"] = {
            "income": Decimal("0"),
            "expenditures": Decimal("0"),
            "net": Decimal("0"),
            "savings_rate": None,
        }

        cards = views.overview_cards(summary)["cards"]

        self.assertEqual(
            [(card["value"], card["change"]) for card in cards],
            [
                ("1,000.00 EUR", None),
                ("600.00 EUR", None),
                ("400.00 EUR", "▲ +400.00 EUR"),
                (None, None),
            ],
        )


class ConvertedOverviewViewTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.dollar = self.create_currency(name="US Dollar", code="USD")
        self.yen = self.create_currency(name="Yen", code="JPY")
        self.euro_account = self.create_account(name="Euro", currency=self.euro)
        self.dollar_account = self.create_account(name="Dollar", currency=self.dollar)
        self.user.settings.base_currency = self.euro
        self.user.settings.save()
        ExchangeRate.objects.create(
            author=self.user,
            from_currency=self.dollar,
            to_currency=self.euro,
            rate=Decimal("0.5"),
        )
        self.client.force_login(self.user)

    def test_all_currencies_section(self):
        self.create_income(amount=Decimal("1000"), account=self.euro_account)
        self.create_expenditure(amount=Decimal("100"), account=self.dollar_account)

        response = self.client.get(reverse("analytics:list"))

        cards = response.context["converted_cards"]
        self.assertEqual(
            [(card["label"], card["value"]) for card in cards],
            [
                ("Income", "1,000.00 EUR"),
                ("Expenditures", "50.00 EUR"),
                ("Net", "950.00 EUR"),
                ("Savings rate", "95.0%"),
                ("Net worth", "950.00 EUR"),
            ],
        )
        self.assertContains(response, "All currencies in Euro")
        self.assertContains(response, "net-worth-chart")
        self.assertContains(response, 'id="converted-data"')
        self.assertNotContains(response, "missing-rates")

    def test_currencies_without_a_rate_are_listed(self):
        yen_account = self.create_account(name="Yen", currency=self.yen)
        self.create_income(amount=Decimal("1000"), account=yen_account)

        response = self.client.get(reverse("analytics:list"))

        self.assertContains(response, "missing-rates")
        self.assertContains(response, "JPY.")
        self.assertContains(response, reverse("currencies:rate-create"))

    def test_hidden_without_a_base_currency(self):
        self.user.settings.base_currency = None
        self.user.settings.save()
        self.create_income(amount=Decimal("1000"), account=self.dollar_account)

        response = self.client.get(reverse("analytics:list"))

        self.assertNotIn("converted_cards", response.context)
        self.assertNotContains(response, "All currencies in")


class AnalyticsTabsTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.category = self.create_category(name="Food")
        self.create_income(amount=Decimal("1000"))
        self.create_expenditure(
            amount=Decimal("250"), category=self.category, description="Groceries"
        )
        self.client.force_login(self.user)

    def get(self, **params):
        return self.client.get(reverse("analytics:list"), params)

    def test_each_tab_shows_its_own_content(self):
        # The class names also appear in the chart script, so look for markup.
        spending_chart = 'data-items="categories"'
        cases = {
            "overview": ("overview-card", spending_chart),
            "spending": (spending_chart, "overview-card"),
            "accounts": ('id="chartContainer"', spending_chart),
            "largest": ("Groceries", spending_chart),
        }

        for tab, (shown, hidden) in cases.items():
            with self.subTest(tab):
                response = self.get(tab=tab)

                self.assertEqual(response.context["tab"], tab)
                self.assertContains(response, shown)
                self.assertNotContains(response, hidden)

    def test_only_the_accounts_tab_runs_the_account_reports(self):
        for tab in ("overview", "spending", "largest"):
            with self.subTest(tab):
                self.assertNotIn("reports", self.get(tab=tab).context)

        self.assertIn("reports", self.get(tab="accounts").context)

    def test_unknown_tab_falls_back_to_the_overview(self):
        response = self.get(tab="unknown")

        self.assertEqual(response.context["tab"], "overview")

    def test_tab_links_keep_the_filters(self):
        response = self.get(report_unit=constants.DAYS, tab="spending")

        tabs = response.context["tabs"]
        self.assertEqual(
            [(tab["label"], tab["active"]) for tab in tabs],
            [
                ("Overview", False),
                ("Spending", True),
                ("Accounts", False),
                ("Largest expenditures", False),
                ("Recurring", False),
                ("Ask", False),
            ],
        )
        self.assertEqual(tabs[2]["url"], "?report_unit=days&tab=accounts")
        self.assertContains(
            response, '<input type="hidden" name="tab" value="spending">'
        )

    def test_no_data(self):
        self.account.is_active = False
        self.account.save()

        for tab in ("overview", "spending", "accounts", "largest", "recurring"):
            with self.subTest(tab):
                self.assertContains(self.get(tab=tab), "No data")

    def test_recurring_tab(self):
        last = timezone.localdate() - timedelta(days=2)
        transactions = [
            self.create_expenditure(
                amount=Decimal("9.99"),
                description="Music",
                date=last - relativedelta(months=months),
            )
            for months in (3, 2, 1, 0)
        ]

        # Includes the unread count for the bell in the navigation.
        with self.assertNumQueries(6):
            response = self.get(tab="recurring")

        self.assertNotIn("overview", response.context)
        payments = response.context["recurring"]["payments"]
        self.assertEqual(
            [(p["description"], p["frequency_label"]) for p in payments],
            [("Music", "Monthly")],
        )
        self.assertContains(response, "recurring-table")
        self.assertContains(response, "9.99 BGN")
        self.assertContains(
            response, reverse("transactions:detail", args=[transactions[-1].pk])
        )

    def test_recurring_tab_in_bulgarian(self):
        last = timezone.localdate() - timedelta(days=2)
        for months in (3, 2, 1, 0):
            self.create_expenditure(
                amount=Decimal("9.99"),
                description="Music",
                date=last - relativedelta(months=months),
            )

        # override() restores the language that LocaleMiddleware switches to.
        with translation.override("bg"):
            response = self.get(tab="recurring")

        self.assertContains(response, "Повтарящи се плащания")
        self.assertContains(response, "Месечно")

    def test_recurring_tab_uses_the_end_date(self):
        response = self.get(tab="recurring", end_date="11/30/2025")

        self.assertEqual(response.context["recurring"]["end_date"], date(2025, 11, 30))
        self.assertContains(response, "No data")


class StatisticsExportTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user(email="john.doe@example.com", password="password")
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Wallet", currency=self.currency)
        self.client.force_login(self.user)

    def export(self, **params):
        response = self.client.get(
            reverse("analytics:list"), {**params, "export": "csv"}
        )
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        content = response.content.decode("utf-8")
        self.assertTrue(content.startswith("﻿"))
        return response, list(csv.reader(io.StringIO(content.lstrip("﻿"))))

    def test_largest_expenditures(self):
        food = self.create_category(name="Храна")
        today = timezone.localdate()
        self.create_expenditure(
            amount=Decimal("80"), category=food, description="Market", date=today
        )
        self.create_expenditure(amount=Decimal("20"), description="Bus", date=today)

        response, rows = self.export(tab="largest")

        self.assertIn("largest-expenditures-", response["Content-Disposition"])
        self.assertEqual(
            rows,
            [
                ["Currency", "Date", "Description", "Category", "Account", "Amount"],
                ["EUR", today.isoformat(), "Market", "Храна", "Wallet", "80.00"],
                ["EUR", today.isoformat(), "Bus", "", "Wallet", "20.00"],
            ],
        )

    def test_formulas_are_exported_as_text(self):
        self.create_expenditure(
            amount=Decimal("5"),
            description='=HYPERLINK("http://example.com")',
            date=timezone.localdate(),
        )

        response, rows = self.export(tab="largest")

        self.assertEqual(rows[1][2], '\'=HYPERLINK("http://example.com")')
        self.assertEqual(rows[1][5], "5.00")

    def test_recurring_payments(self):
        last = timezone.localdate() - timedelta(days=2)
        for months in (3, 2, 1, 0):
            self.create_expenditure(
                amount=Decimal("9.99"),
                description="Music",
                date=last - relativedelta(months=months),
            )

        response, rows = self.export(tab="recurring")

        self.assertIn("recurring-payments-", response["Content-Disposition"])
        self.assertEqual(
            rows[0],
            [
                "Currency",
                "Description",
                "Category",
                "Frequency",
                "Amount",
                "Per month",
                "Last payment",
                "Next expected",
            ],
        )
        self.assertEqual(
            rows[1],
            [
                "EUR",
                "Music",
                "",
                "Monthly",
                "9.99",
                "9.99",
                last.isoformat(),
                (last + relativedelta(months=1)).isoformat(),
            ],
        )

    def test_export_link_keeps_the_filters(self):
        self.create_expenditure(amount=Decimal("20"))

        response = self.client.get(
            reverse("analytics:list"), {"tab": "largest", "report_unit": "days"}
        )

        self.assertEqual(
            response.context["export_url"], "?tab=largest&report_unit=days&export=csv"
        )
        self.assertContains(response, 'id="exportStatistics"')

    def test_only_the_table_tabs_export(self):
        self.create_expenditure(amount=Decimal("20"))

        response = self.client.get(
            reverse("analytics:list"), {"tab": "spending", "export": "csv"}
        )

        self.assertEqual(response["Content-Type"], "text/html; charset=utf-8")
        self.assertNotIn("export_url", response.context)
