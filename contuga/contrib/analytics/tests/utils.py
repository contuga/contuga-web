from dateutil.relativedelta import relativedelta
from django.utils import timezone

from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.contrib.transactions.models import Transaction

from ..constants import DAYS, MONTHS


def create_empty_reports(last_date, report_unit=MONTHS, hasBalance=True):
    reports = []

    if report_unit == MONTHS:
        range_end = 6
    else:
        range_end = (last_date - (last_date - relativedelta(months=1))).days + 1

    for i in reversed(range(1, range_end)):
        if report_unit == MONTHS:
            date = last_date - relativedelta(months=i)
        else:
            date = last_date - relativedelta(days=i)

        report = {
            "month": date.month,
            "year": date.year,
            "income": 0,
            "expenditures": 0,
        }

        if hasBalance:
            report["balance"] = 0

        if report_unit == DAYS:
            report["day"] = date.day

        reports.append(report)

    return reports


def create_transfer(from_account, to_account, amount, date=None):
    date = date or timezone.localdate()
    expenditure = Transaction.objects.create(
        type=EXPENDITURE,
        amount=amount,
        author=from_account.owner,
        account=from_account,
        date=date,
    )
    return Transaction.objects.create(
        type=INCOME,
        amount=amount,
        author=to_account.owner,
        account=to_account,
        date=date,
        expenditure_counterpart=expenditure,
    )
