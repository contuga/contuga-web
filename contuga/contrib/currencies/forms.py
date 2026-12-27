from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

# As many as there are --series colours in _theme.scss.
MAX_CHART_CURRENCIES = 8


def date_input():
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class BaseCurrencyForm(forms.Form):
    base_currency = forms.ChoiceField(label=_("Base currency"))

    def __init__(self, own, others, *args, **kwargs):
        """The ComparedCurrency lists to choose from."""
        super().__init__(*args, **kwargs)
        self.choices = {currency.key: currency for currency in [*own, *others]}
        self.own_choices = [(currency.key, currency.name) for currency in own]
        self.other_choices = [
            (
                currency.key,
                (
                    f"{currency.name} ({currency.code})"
                    if currency.code and currency.code != currency.name
                    else currency.name
                ),
            )
            for currency in others
        ]
        self.fields["base_currency"].choices = (
            [
                (_("Your currencies"), self.own_choices),
                (_("Other currencies"), self.other_choices),
            ]
            if own and others
            else self.own_choices + self.other_choices
        )

    def clean_base_currency(self):
        return self.choices[self.cleaned_data["base_currency"]]


class RatesOnDateForm(BaseCurrencyForm):
    date = forms.DateField(label=_("Date"), widget=date_input())

    def clean_date(self):
        date = self.cleaned_data["date"]
        if date > timezone.localdate():
            raise forms.ValidationError(_("The date cannot be in the future."))
        return date


class RateChartForm(BaseCurrencyForm):
    currencies = forms.MultipleChoiceField(
        label=_("Currencies"),
        widget=forms.CheckboxSelectMultiple,
        error_messages={"required": _("Choose at least one currency.")},
    )
    start_date = forms.DateField(label=_("Start date"), widget=date_input())
    end_date = forms.DateField(label=_("End date"), widget=date_input())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["currencies"].choices = self.own_choices + self.other_choices

    @property
    def own_checkboxes(self):
        return list(self["currencies"])[: len(self.own_choices)]

    @property
    def other_checkboxes(self):
        return list(self["currencies"])[len(self.own_choices) :]

    def clean_currencies(self):
        selected = set(self.cleaned_data["currencies"])
        return [currency for key, currency in self.choices.items() if key in selected]

    def clean_end_date(self):
        end_date = self.cleaned_data["end_date"]
        if end_date > timezone.localdate():
            raise forms.ValidationError(_("The end date cannot be in the future."))
        return end_date

    def clean(self):
        cleaned_data = super().clean()

        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")
        if start_date and end_date and start_date > end_date:
            self.add_error(
                "start_date", _("The start date cannot be after the end date.")
            )

        base_currency = cleaned_data.get("base_currency")
        if base_currency and "currencies" in cleaned_data:
            # The base currency against itself is always 1.
            currencies = [
                currency
                for currency in cleaned_data["currencies"]
                if currency != base_currency
            ]
            if not currencies:
                self.add_error(
                    "currencies", _("Choose a currency other than the base one.")
                )
            elif len(currencies) > MAX_CHART_CURRENCIES:
                self.add_error(
                    "currencies",
                    _("Choose up to %(count)d currencies.")
                    % {"count": MAX_CHART_CURRENCIES},
                )
            cleaned_data["currencies"] = currencies

        return cleaned_data
