from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Currency, ExchangeRate


class ExchangeRateForm(forms.ModelForm):
    class Meta:
        model = ExchangeRate
        fields = ("from_currency", "to_currency", "rate", "date")
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.author = user
        currencies = Currency.objects.filter(author=user)
        self.fields["from_currency"].queryset = currencies
        self.fields["to_currency"].queryset = currencies

    def clean(self):
        cleaned_data = super().clean()

        if cleaned_data.get("from_currency") and cleaned_data.get(
            "from_currency"
        ) == cleaned_data.get("to_currency"):
            self.add_error("to_currency", _("Choose a different currency."))

        return cleaned_data
