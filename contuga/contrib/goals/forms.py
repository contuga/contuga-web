from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from contuga.contrib.accounts.models import Account

from .models import Goal


class GoalForm(forms.ModelForm):
    class Meta:
        model = Goal
        fields = ("name", "account", "amount", "date")
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.author = user
        # With the goal's own account, which may have been deactivated since.
        self.fields["account"].queryset = Account.objects.filter(
            Q(is_active=True) | Q(pk=self.instance.account_id), owner=user
        )

    def clean_date(self):
        date = self.cleaned_data["date"]
        if date and "date" in self.changed_data and date < timezone.localdate():
            raise ValidationError(_("Choose a date that isn't in the past."))
        return date
