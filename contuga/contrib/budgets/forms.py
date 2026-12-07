from django import forms

from contuga.contrib.categories.models import Category
from contuga.contrib.currencies.models import Currency
from contuga.contrib.transactions.constants import INCOME

from .models import Budget


def budget_categories(user):
    return Category.objects.filter(author=user).exclude(transaction_type=INCOME)


class BudgetForm(forms.ModelForm):
    class Meta:
        model = Budget
        fields = ("category", "currency", "amount")

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.author = user
        self.fields["category"].queryset = budget_categories(user)
        self.fields["currency"].queryset = Currency.objects.filter(author=user)
