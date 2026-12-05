from rest_framework.filters import BaseFilterBackend

from .constants import REPORT_UNIT_CHOICES


class ReportsFilterBackend(BaseFilterBackend):
    def get_schema_operation_parameters(self, view):
        return [
            {
                "name": "report_unit",
                "required": False,
                "in": "query",
                "description": "Group the reports by day or by month. Defaults to months.",
                "schema": {
                    "type": "string",
                    "enum": [value for value, label in REPORT_UNIT_CHOICES],
                },
            },
            {
                "name": "start_date",
                "required": False,
                "in": "query",
                "description": "First day of the reports. Defaults to five months ago "
                "for monthly reports and one month ago for daily reports.",
                "schema": {"type": "string", "format": "date"},
            },
            {
                "name": "end_date",
                "required": False,
                "in": "query",
                "description": "Last day of the reports. Defaults to today.",
                "schema": {"type": "string", "format": "date"},
            },
            {
                "name": "category",
                "required": False,
                "in": "query",
                "description": "Report on this category, per currency, instead of "
                "on each account.",
                "schema": {"type": "string", "format": "uuid"},
            },
        ]
