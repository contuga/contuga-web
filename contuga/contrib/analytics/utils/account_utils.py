from decimal import Decimal

from django.db.models import DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce

from contuga.contrib.accounts.models import Account

from .. import constants
from .common_utils import construct_date_string


def get_accounts(user, end_date):
    return (
        Account.objects.active(owner=user)
        .values("pk", "name", "currency__code", "currency__name")
        .annotate(
            balance=Coalesce(
                Sum(
                    "transactions__amount",
                    filter=Q(
                        transactions__type="income", transactions__date__lte=end_date
                    ),
                ),
                Value(Decimal("0.00")),
                output_field=DecimalField(),
            )
            - Coalesce(
                Sum(
                    "transactions__amount",
                    filter=Q(
                        transactions__type="expenditure",
                        transactions__date__lte=end_date,
                    ),
                ),
                Value(Decimal("0.00")),
                output_field=DecimalField(),
            )
        )
        .order_by("name", "created_at")
    )


def get_accounts_data(transactions, start_date, end_date, truncClass):
    queryset = transactions.filter(
        date__gte=start_date,
        date__lte=end_date,
    ).annotate(created_on=truncClass("date"))

    values = ["account__pk", "created_on"]

    return (
        queryset.values(*values).annotate(
            income=Coalesce(
                Sum("amount", filter=Q(type="income")),
                Value(Decimal("0.00")),
                output_field=DecimalField(),
            ),
            expenditures=Coalesce(
                Sum("amount", filter=Q(type="expenditure")),
                Value(Decimal("0.00")),
                output_field=DecimalField(),
            ),
        )
        # order_by() is used to remove the default ordering from Group By
        # https://docs.djangoproject.com/en/2.2/topics/db/aggregation/#interaction-with-default-ordering-or-order-by
        .order_by()
    )


def group_account_reports(accounts, aggregated_data, report_unit):
    grouped_reports = {
        account["pk"]: {
            "pk": account["pk"],
            "name": account["name"],
            "currency": {
                "code": account["currency__code"],
                "name": account["currency__name"],
            },
            "balance": account["balance"],
            "reports": {},
        }
        for account in accounts
    }

    for item in aggregated_data:
        account = grouped_reports[item["account__pk"]]

        year = item["created_on"].year
        month = item["created_on"].month

        report = {
            "month": month,
            "year": year,
            "income": item["income"],
            "expenditures": item["expenditures"],
        }

        if report_unit == constants.DAYS:
            day = item["created_on"].day
            key = construct_date_string(year, month, day)
            report["day"] = day
        else:
            key = construct_date_string(year, month)

        account["reports"][key] = report

    return list(grouped_reports.values())
