from datetime import datetime

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from contuga.contrib.accounts.models import Account

from . import parsing

EXTENSIONS = (".csv", ".txt")

COLUMN_CHOICES = (
    ("", _("Ignore")),
    ("date", _("Date")),
    ("description", _("Description")),
    ("amount", _("Amount")),
    ("debit", _("Debit (money out)")),
    ("credit", _("Credit (money in)")),
    ("reference", _("Reference")),
    ("currency", _("Currency")),
    ("fee", _("Fee")),
    ("balance", _("Balance")),
    ("status", _("Status")),
    ("product", _("Product")),
)
SINGLE_COLUMNS = [
    key for key, _label in COLUMN_CHOICES if key not in ("", "description")
]
SAMPLE = datetime(2026, 1, 31, 18, 45, 30)


class UploadForm(forms.Form):
    account = forms.ModelChoiceField(
        label=_("Account"), queryset=Account.objects.none()
    )
    file = forms.FileField(
        label=_("Statement"),
        help_text=_("The CSV file your bank exports, up to 2 MB."),
        widget=forms.ClearableFileInput(attrs={"accept": ",".join(EXTENSIONS)}),
    )

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = Account.objects.active(owner=user)

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if not upload.name.lower().endswith(EXTENSIONS):
            raise ValidationError(_("Choose a CSV file."))
        if upload.size > parsing.MAX_BYTES:
            raise ValidationError(_("The file is larger than 2 MB."))
        return upload


class MappingForm(forms.Form):
    """What each column holds, and how to read the values."""

    header_row = forms.IntegerField(
        label=_("Header on line"),
        min_value=1,
        help_text=_("The line with the column names."),
    )
    date_format = forms.ChoiceField(
        label=_("Date format"),
        choices=[("", "---------")]
        + [
            (date_format, SAMPLE.strftime(date_format))
            for date_format in parsing.DATE_FORMATS
        ],
    )
    decimal_separator = forms.ChoiceField(
        label=_("Decimal separator"),
        choices=((".", _("Point: 1234.56")), (",", _("Comma: 1234,56"))),
    )
    inverted = forms.BooleanField(
        label=_("Spending is shown as a positive amount"), required=False
    )
    product_value = forms.CharField(
        label=_("Only the product"),
        required=False,
        help_text=_("For statements that mix several pockets or products."),
    )
    status_values = forms.CharField(
        label=_("Only the statuses"),
        required=False,
        help_text=_("Separated by commas, such as COMPLETED."),
    )

    def __init__(self, table, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.table = table
        self.width = max(len(row) for row in table.rows)
        for index in range(self.width):
            self.fields[f"column_{index}"] = forms.ChoiceField(
                label=_("Column %(number)d") % {"number": index + 1},
                choices=COLUMN_CHOICES,
                required=False,
                widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
            )

    @classmethod
    def initial_from(cls, mapping):
        initial = {
            "header_row": mapping.header_row + 1,
            "date_format": mapping.date_format,
            "decimal_separator": mapping.decimal_separator,
            "inverted": mapping.inverted,
            "product_value": mapping.product_value,
            "status_values": ", ".join(mapping.status_values),
        }
        for key in SINGLE_COLUMNS:
            index = getattr(mapping, key)
            if index is not None:
                initial[f"column_{index}"] = key
        for index in mapping.description:
            initial[f"column_{index}"] = "description"
        return initial

    def column_fields(self):
        return [self[f"column_{index}"] for index in range(self.width)]

    def clean(self):
        data = super().clean()
        if data.get("header_row") and data["header_row"] > len(self.table.rows):
            self.add_error("header_row", _("The file has fewer lines."))

        chosen = [data.get(f"column_{index}") for index in range(self.width)]
        for key in SINGLE_COLUMNS:
            if chosen.count(key) > 1:
                raise ValidationError(
                    _("Only one column can be “%(column)s”.")
                    % {"column": dict(COLUMN_CHOICES)[key]}
                )
        if "date" not in chosen:
            raise ValidationError(_("Choose the date column."))
        if "description" not in chosen:
            raise ValidationError(_("Choose at least one description column."))
        has_amount = "amount" in chosen
        has_debit_credit = "debit" in chosen or "credit" in chosen
        if has_amount == has_debit_credit:
            raise ValidationError(
                _("Choose either an amount column, or debit and credit columns.")
            )
        return data

    def mapping(self, preset=""):
        data = self.cleaned_data
        chosen = [data.get(f"column_{index}") for index in range(self.width)]
        mapping = parsing.Mapping(
            header_row=data["header_row"] - 1,
            description=[i for i, key in enumerate(chosen) if key == "description"],
            date_format=data["date_format"],
            decimal_separator=data["decimal_separator"],
            inverted=data["inverted"],
            product_value=data["product_value"].strip(),
            status_values=[
                value.strip()
                for value in data["status_values"].split(",")
                if value.strip()
            ],
            preset=preset,
        )
        for key in SINGLE_COLUMNS:
            if key in chosen:
                setattr(mapping, key, chosen.index(key))
        return mapping
