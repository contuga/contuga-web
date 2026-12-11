import io

from django.http import HttpResponse
from django.utils.translation import gettext as _

from contuga.utils import SafeCSVWriter


def csv_response(filename, header, rows):
    """A CSV download. The byte order mark makes Excel read Cyrillic as
    UTF-8; amounts keep a plain decimal point and dates are ISO."""
    content = io.StringIO()
    content.write("﻿")
    writer = SafeCSVWriter(content)
    writer.writerow(header)
    writer.writerows(rows)

    return HttpResponse(
        content.getvalue(),
        content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def currency_label(currency):
    return currency["code"] or currency["name"]


def largest_expenditures(overview):
    period = overview["period"]
    return csv_response(
        f"largest-expenditures-{period['start_date']}-{period['end_date']}.csv",
        [
            _("Currency"),
            _("Date"),
            _("Description"),
            _("Category"),
            _("Account"),
            _("Amount"),
        ],
        [
            [
                currency_label(summary["currency"]),
                expenditure["date"].isoformat(),
                expenditure["description"],
                expenditure["category"] or "",
                expenditure["account"],
                expenditure["amount"],
            ]
            for summary in overview["currencies"]
            for expenditure in summary["largest_expenditures"]
        ],
    )


def recurring_payments(recurring):
    return csv_response(
        f"recurring-payments-{recurring['end_date']}.csv",
        [
            _("Currency"),
            _("Description"),
            _("Category"),
            _("Frequency"),
            _("Amount"),
            _("Per month"),
            _("Last payment"),
            _("Next expected"),
        ],
        [
            [
                currency_label(payment["currency"]),
                payment["description"],
                payment["category"] or "",
                payment["frequency_label"],
                payment["amount"],
                payment["monthly_amount"],
                payment["last_date"].isoformat(),
                payment["next_date"].isoformat(),
            ]
            for payment in recurring["payments"]
        ],
    )
