from django.utils.translation import gettext as _

from contuga.utils import SafeCSVWriter


class _Echo:
    """A file-like object for csv.writer that hands each line back."""

    def write(self, value):
        return value


def csv_rows(transactions):
    """The transactions as CSV lines, for a streaming response. Amounts use a
    plain decimal point and dates are ISO, so spreadsheets read them the same
    in every language. The byte order mark makes Excel read Cyrillic as
    UTF-8."""
    writer = SafeCSVWriter(_Echo())

    yield "﻿"
    yield writer.writerow(
        [
            _("Date"),
            _("Type"),
            _("Amount"),
            _("Currency"),
            _("Account"),
            _("Category"),
            _("Tags"),
            _("Description"),
            _("Transfer"),
        ]
    )
    for transaction in transactions:
        currency = transaction.account.currency
        yield writer.writerow(
            [
                transaction.date.isoformat(),
                transaction.get_type_display(),
                transaction.amount,
                (currency.code or currency.name) if currency else "",
                transaction.account.name,
                transaction.category.name if transaction.category else "",
                "; ".join(tag.name for tag in transaction.tags.all()),
                transaction.description,
                _("Yes") if transaction.is_part_of_transfer else _("No"),
            ]
        )
