from django import forms
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from contuga.contrib.accounts.models import Account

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
    account = forms.ModelChoiceField(
        label=_("Account"),
        queryset=Account.objects.none(),
        required=False,
        empty_label=_("Don't book"),
    )

    def __init__(self, connection, *args, **kwargs):
        super().__init__(*args, **kwargs)
        portfolio = connection.portfolio
        field = self.fields["account"]
        # Not one that already belongs to another portfolio.
        field.queryset = Account.objects.active(
            owner=connection.user, currency__code__iexact=CURRENCY
        ).filter(Q(portfolio=None) | Q(portfolio=portfolio))
        field.initial = portfolio.accounts.first()
