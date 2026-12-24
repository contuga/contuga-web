from django import forms
from django.utils.translation import gettext_lazy as _

from contuga.contrib.accounts.models import Account
from contuga.contrib.investments.forms import AccountChoiceField, chosen_account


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
        self.connection = connection
        self.codes = codes
        linked = {
            linked.currency_code: str(linked.account_id)
            for linked in connection.linked_accounts.all()
        }
        for code in codes:
            self.fields[code] = AccountChoiceField(
                label=code,
                queryset=Account.objects.active(
                    owner=connection.user, currency__code__iexact=code
                ),
                new_name=f"Trading 212 {code}",
                empty_label=_("Don't import"),
                initial=linked.get(code),
            )

    def accounts(self):
        """The chosen account for each currency; new ones are created."""
        return {
            code: chosen_account(
                self.connection.user,
                self.cleaned_data[code],
                f"Trading 212 {code}",
                code,
            )
            for code in self.codes
        }
