from contuga.contrib.accounts.models import Account

from .. import constants
from . import aggregates
from .common_utils import construct_date_string


def get_accounts(user, end_date):
    return (
        Account.objects.active(owner=user)
        .values("pk", "name", "currency__code", "currency__name")
        .annotate(
            balance=aggregates.balance_change(
                prefix="transactions__", date__lte=end_date
            )
        )
        .order_by("name", "created_at")
    )


def get_accounts_data(transactions, start_date, end_date, truncClass):
    return (
        transactions.filter(date__gte=start_date, date__lte=end_date)
        .annotate(created_on=truncClass("date"))
        .values("account__pk", "created_on")
        .annotate(
            income=aggregates.income(),
            expenditures=aggregates.expenditures(),
            change=aggregates.balance_change(),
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
            "change": item["change"],
        }

        if report_unit == constants.DAYS:
            day = item["created_on"].day
            key = construct_date_string(year, month, day)
            report["day"] = day
        else:
            key = construct_date_string(year, month)

        account["reports"][key] = report

    return list(grouped_reports.values())
