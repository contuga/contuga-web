from django import forms
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from contuga.contrib.accounts.models import Account
from contuga.contrib.investments.forms import AccountChoiceField, chosen_account

from .services import CURRENCY


class KeysForm(forms.Form):
    api_key = forms.CharField(
        label=_("Public API key"),
        max_length=1000,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )
    user_key = forms.CharField(
        label=_("User key"),
        max_length=1000,
        widget=forms.PasswordInput(attrs={"autocomplete": "off"}),
    )


class AccountForm(forms.Form):
    NEW_NAME = f"eToro {CURRENCY}"

    def __init__(self, connection, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.connection = connection
        portfolio = connection.portfolio
        current = portfolio.accounts.first()
        self.fields["account"] = AccountChoiceField(
            label=_("Account"),
            # Not one that already belongs to another portfolio.
            queryset=Account.objects.active(
                owner=connection.user, currency__code__iexact=CURRENCY
            ).filter(Q(portfolio=None) | Q(portfolio=portfolio)),
            new_name=self.NEW_NAME,
            empty_label=_("Don't book"),
            initial=str(current.pk) if current else None,
        )

    def account(self):
        """The chosen account, created if it's new."""
        return chosen_account(
            self.connection.user,
            self.cleaned_data["account"],
            self.NEW_NAME,
            CURRENCY,
        )
