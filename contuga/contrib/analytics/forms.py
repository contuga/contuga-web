from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from contuga.contrib.categories import models as category_models

from .constants import MIN_DATE, MONTHS, REPORT_UNIT_CHOICES


class ReportsFilterForm(forms.Form):
    report_unit = forms.ChoiceField(
        label=_("Report unit"),
        choices=REPORT_UNIT_CHOICES,
        initial=MONTHS,
        required=False,
    )
    start_date = forms.DateField(label=_("Start date"), required=False)
    end_date = forms.DateField(label=_("End date"), required=False)
    category = forms.ModelChoiceField(
        label=_("Category"), required=False, queryset=None
    )

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["category"].queryset = category_models.Category.objects.filter(
            author=user
        )

    def clean_start_date(self):
        start_date = self.cleaned_data.get("start_date")

        if start_date and start_date < MIN_DATE:
            self.add_error(
                "start_date",
                ValidationError(
                    message=_("The start date cannot be before 2019."), code="invalid"
                ),
            )
        else:
            return start_date

    def clean_end_date(self):
        end_date = self.cleaned_data.get("end_date")
        max_date = timezone.localdate()

        if end_date and end_date > max_date:
            self.add_error(
                "end_date",
                ValidationError(
                    message=_("The end date cannot be in the future."), code="invalid"
                ),
            )
        elif end_date and end_date < MIN_DATE:
            self.add_error(
                "end_date",
                ValidationError(
                    message=_("The end date cannot be before 2019."), code="invalid"
                ),
            )
        else:
            return end_date

    def clean(self):
        cleaned_data = super().clean()

        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")

        if start_date and end_date and start_date > end_date:
            self.add_error(
                "start_date",
                ValidationError(
                    message=_("The start date cannot be after the end date."),
                    code="invalid",
                ),
            )

        return cleaned_data
