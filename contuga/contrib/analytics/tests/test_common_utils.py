from datetime import date, datetime, timezone
from unittest import mock

from django.test import SimpleTestCase, override_settings

from contuga.contrib.analytics import constants
from contuga.contrib.analytics.utils.common_utils import (
    get_date_limits,
    process_monthly_reports,
)


class CommonUtilsDateLimitsTestCase(SimpleTestCase):
    def test_get_date_limits_keeps_the_given_dates_for_day_reports(self):
        start_date, end_date = get_date_limits(
            start_date=date(2026, 9, 15),
            end_date=date(2026, 10, 3),
            report_unit=constants.DAYS,
            conf={"default_period": {"months": 1}},
        )

        self.assertEqual(start_date, date(2026, 9, 15))
        self.assertEqual(end_date, date(2026, 10, 3))

    def test_get_date_limits_starts_month_reports_on_the_first(self):
        start_date, end_date = get_date_limits(
            start_date=date(2026, 9, 15),
            end_date=date(2026, 10, 3),
            report_unit=constants.MONTHS,
            conf={"default_period": {"months": 5}},
        )

        self.assertEqual(start_date, date(2026, 9, 1))
        self.assertEqual(end_date, date(2026, 10, 3))

    @mock.patch("django.utils.timezone.localdate", return_value=date(2026, 10, 17))
    def test_get_date_limits_defaults_for_day_reports(self, _):
        start_date, end_date = get_date_limits(
            start_date=None,
            end_date=None,
            report_unit=constants.DAYS,
            conf={"default_period": {"months": 1}},
        )

        self.assertEqual(start_date, date(2026, 9, 17))
        self.assertEqual(end_date, date(2026, 10, 17))

    @mock.patch("django.utils.timezone.localdate", return_value=date(2026, 10, 17))
    def test_get_date_limits_defaults_to_whole_months_for_month_reports(self, _):
        start_date, end_date = get_date_limits(
            start_date=None,
            end_date=None,
            report_unit=constants.MONTHS,
            conf={"default_period": {"months": 5}},
        )

        self.assertEqual(start_date, date(2026, 5, 1))
        self.assertEqual(end_date, date(2026, 10, 17))

    @override_settings(TIME_ZONE="Europe/Sofia")
    def test_get_date_limits_uses_the_project_timezone_for_today(self):
        # 22:30 UTC is already the next day in Sofia.
        now = datetime(2026, 10, 17, 22, 30, tzinfo=timezone.utc)

        with mock.patch("django.utils.timezone.now", return_value=now):
            _, end_date = get_date_limits(
                start_date=None,
                end_date=None,
                report_unit=constants.DAYS,
                conf={"default_period": {"months": 1}},
            )

        self.assertEqual(end_date, date(2026, 10, 18))


class ProcessMonthlyReportsTestCase(SimpleTestCase):
    def test_months_are_filled_in_across_a_year_boundary(self):
        reports = [{"reports": {}}]

        process_monthly_reports(reports, date(2025, 11, 1), date(2026, 1, 15))

        self.assertEqual(
            [(report["year"], report["month"]) for report in reports[0]["reports"]],
            [(2025, 11), (2025, 12), (2026, 1)],
        )
