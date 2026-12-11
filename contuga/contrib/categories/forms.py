from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from contuga.contrib.accounts.models import Account
from contuga.contrib.tags.models import Tag
from contuga.contrib.transactions.models import Transaction

from . import constants
from .models import Category, CategoryRule


class CategoryUpdateForm(forms.ModelForm):
    def clean_transaction_type(self):
        transaction_type = self.cleaned_data.get("transaction_type")

        if transaction_type == constants.ALL:
            return transaction_type
        else:
            other_usages = self.instance.transactions.exclude(type=transaction_type)

            if other_usages:
                if transaction_type == constants.EXPENDITURE:
                    other_type = _("Income")
                else:
                    other_type = _("Expenditure")
                message = _(
                    f"This category is still used for transactions of type {other_type}. "
                    "Please, fix all transactions before changing the category type."
                )

                self.add_error(
                    "transaction_type", ValidationError(message=message, code="invalid")
                )
            return transaction_type

    class Meta:
        model = Category
        fields = ("name", "transaction_type", "description")


class CategoryRuleForm(forms.ModelForm):
    class Meta:
        model = CategoryRule
        fields = (
            "pattern",
            "match_type",
            "transaction_type",
            "category",
            "tags",
            "account",
            "amount_min",
            "amount_max",
            "is_enabled",
        )

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.author = user
        self.fields["category"].queryset = Category.objects.filter(author=user)
        self.fields["tags"].queryset = Tag.objects.filter(author=user)
        self.fields["account"].queryset = Account.objects.active(owner=user)
        self.fields["tags"].required = False


class TryRuleForm(forms.Form):
    description = forms.CharField(label=_("Description"), max_length=1000)
    transaction_type = forms.ChoiceField(
        label=_("Type"),
        choices=constants.TRANSACTION_TYPE_CHOICES[:2],
        initial=constants.EXPENDITURE,
    )


class SuggestRuleForm(TryRuleForm):
    """The fields of a transaction being entered; account and amount only
    narrow the rules when they are given."""

    account = forms.ModelChoiceField(queryset=Account.objects.none(), required=False)
    amount = forms.DecimalField(required=False)

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = Account.objects.filter(owner=user)


class ApplyRulesForm(forms.Form):
    date_from = forms.DateField(
        label=_("From"),
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    date_to = forms.DateField(
        label=_("To"),
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    replace = forms.BooleanField(
        label=_("Also change transactions that already have a category"),
        required=False,
    )

    def transactions(self, user):
        """The transactions the rules may change, transfers excepted."""
        transactions = (
            Transaction.objects.filter(
                author=user,
                expenditure_counterpart__isnull=True,
                income_counterpart__isnull=True,
            )
            .exclude(description="")
            .select_related("account", "category")
            .prefetch_related("tags")
            .order_by("-date", "-created_at")
        )
        data = self.cleaned_data
        if data["date_from"]:
            transactions = transactions.filter(date__gte=data["date_from"])
        if data["date_to"]:
            transactions = transactions.filter(date__lte=data["date_to"])
        if not data["replace"]:
            transactions = transactions.filter(category__isnull=True)
        return transactions
