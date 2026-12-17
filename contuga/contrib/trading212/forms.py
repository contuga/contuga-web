from django import forms
from django.utils.translation import gettext_lazy as _

from contuga.contrib.accounts.models import Account


class KeysForm(forms.Form):
    key_id = forms.CharField(
        label=_("API key ID"),
        max_length=500,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    secret = forms.CharField(
        label=_("Secret key"),
        max_length=500,
        widget=forms.PasswordInput(attrs={"autocomplete": "off"}),
    )


class AccountsForm(forms.Form):
    """The account for each currency in the history."""

    def __init__(self, connection, codes, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.codes = codes
        linked = {
            linked.currency_code: linked.account_id
            for linked in connection.linked_accounts.all()
        }
        for code in codes:
            self.fields[code] = forms.ModelChoiceField(
                label=code,
                queryset=Account.objects.active(
                    owner=connection.user, currency__code__iexact=code
                ),
                required=False,
                initial=linked.get(code),
                empty_label=_("Don't import"),
            )

    def accounts(self):
        return {code: self.cleaned_data[code] for code in self.codes}
