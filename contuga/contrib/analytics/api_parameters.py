from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter

from .constants import REPORT_UNIT_CHOICES

REPORT_UNIT = OpenApiParameter(
    "report_unit",
    str,
    description="Group the reports by day or by month. Defaults to months.",
    enum=[value for value, label in REPORT_UNIT_CHOICES],
)
START_DATE = OpenApiParameter(
    "start_date",
    OpenApiTypes.DATE,
    description="First day of the reports. Defaults to five months ago for monthly "
    "reports and one month ago for daily reports. Monthly reports start on the 1st.",
)
END_DATE = OpenApiParameter(
    "end_date",
    OpenApiTypes.DATE,
    description="Last day of the reports. Defaults to today.",
)
CATEGORY = OpenApiParameter(
    "category",
    OpenApiTypes.UUID,
    description="Report on this category, per currency, instead of on each account.",
)
