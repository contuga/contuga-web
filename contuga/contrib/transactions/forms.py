import json

from django import forms
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

from contuga.contrib.accounts.models import Account
from contuga.contrib.categories import constants as category_constants
from contuga.contrib.receipts import merchant_rules
from contuga.contrib.receipts.documents import RECEIPT_ACCEPT, prepare_receipt
from contuga.contrib.tags.models import Tag

from . import constants, models


class TransactionForm(forms.ModelForm):
    # TODO: Consider using JSONField in the future.
    tags = forms.CharField(label=_("Tags"), required=False, widget=forms.Textarea)
    # Filled by the receipt scan; the saved category is learned for this merchant.
    receipt_merchant = forms.CharField(
        required=False,
        max_length=merchant_rules.MAX_MERCHANT_LENGTH,
        widget=forms.HiddenInput,
    )

    class Meta:
        model = models.Transaction
        fields = (
            "type",
            "amount",
            "account",
            "category",
            "description",
            "date",
            "receipt",
        )
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "receipt": forms.ClearableFileInput(attrs={"accept": RECEIPT_ACCEPT}),
        }
        # A plain FileField, not forms.ImageField: receipts can be PDFs or
        # text files, and ImageField would open the upload with Pillow before
        # the size limit is checked. prepare_receipt does all validation, size
        # first, and decides the kind from the content.
        field_classes = {"receipt": forms.FileField}

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.is_bound and self.instance.is_part_of_transfer:
            type_field = self.fields["type"]
            type_field.disabled = True

        self.fields["date"].required = False

        category_field = self.fields["category"]
        queryset = category_field.queryset.filter(author=user)

        transaction_type = self.data.get("type") if self.data else self.instance.type
        self.update_category_queryset(transaction_type, queryset)

        account_field = self.fields["account"]
        account_field.queryset = account_field.queryset.filter(
            is_active=True, owner=user
        )

    def update_category_queryset(self, type, queryset):
        category_field = self.fields["category"]

        if type == category_constants.INCOME:
            category_field.queryset = queryset.filter(
                transaction_type__in=(category_constants.ALL, category_constants.INCOME)
            )
        else:
            category_field.queryset = queryset.filter(
                transaction_type__in=(
                    category_constants.ALL,
                    category_constants.EXPENDITURE,
                )
            )

    def clean_date(self):
        return self.cleaned_data.get("date") or timezone.localdate()

    def clean_receipt(self):
        receipt = self.cleaned_data.get("receipt")

        if isinstance(receipt, UploadedFile):
            _receipt_input, content = prepare_receipt(receipt)
            return content

        return receipt

    def clean_tags(self):
        tags = self.cleaned_data.get("tags")

        if not tags:
            return []

        try:
            return json.loads(tags)
        except ValueError:
            self.add_error(
                "tags", ValidationError(message=_("Invalid tags"), code="invalid")
            )

        return tags

    def save(self, commit=True):
        instance = super().save(commit=commit)

        instance.tags.clear()

        tags = self.cleaned_data.get("tags")

        for tag in tags:
            value = tag.get("value")

            if not value:
                continue

            tag, _ = Tag.objects.get_or_create(author=instance.author, name=value)

            instance.tags.add(tag)

        if instance.type == constants.EXPENDITURE:
            merchant_rules.remember_category(
                instance.author,
                self.cleaned_data.get("receipt_merchant"),
                instance.category,
            )

        return instance


class TransactionFilterForm(forms.Form):
    def clean_tags(self):
        tags = self.cleaned_data.get("tags")

        if not tags:
            return []

        try:
            values = json.loads(tags)
            if all(isinstance(tag["value"], str) for tag in values):
                return values
        except (ValueError, TypeError, KeyError):
            pass

        self.add_error(
            "tags", ValidationError(message=_("Invalid tags"), code="invalid")
        )
        return tags

    def clean_date(self):
        return self.validate_date_range("date")

    def clean_created_at(self):
        return self.validate_date_range("created_at")

    def clean_updated_at(self):
        return self.validate_date_range("updated_at")

    def validate_date_range(self, field_name):
        value = self.cleaned_data.get(field_name)
        if not value:
            return ""

        date_field = forms.DateField()

        try:
            start_date, end_date = value.split(" - ")
            date_field.clean(start_date)
            date_field.clean(end_date)
        except (ValueError, ValidationError):
            self.add_error(
                field_name,
                ValidationError(message=_("Invalid date range"), code="invalid"),
            )

        return value


class InternalTransferForm(forms.Form):
    from_account = forms.ModelChoiceField(label=_("From"), queryset=None)
    to_account = forms.ModelChoiceField(
        label=pgettext_lazy("preposition, towards", "To"), queryset=None
    )
    amount = forms.DecimalField(label=_("Amount"), min_value=0)
    rate = forms.DecimalField(label=_("Exchange rate"), required=False)
    description = forms.CharField(label=_("Description"), required=False)
    date = forms.DateField(
        label=_("Date"),
        required=False,
        initial=timezone.localdate,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        queryset = Account.objects.active(owner=user).select_related("currency")

        self.fields["from_account"].queryset = queryset
        self.fields["to_account"].queryset = queryset

    def clean(self):
        cleaned_data = super().clean()
        from_account = cleaned_data.get("from_account")
        to_account = cleaned_data.get("to_account")
        rate = cleaned_data.get("rate")

        if from_account and to_account:
            if from_account == to_account:
                self.add_error(
                    NON_FIELD_ERRORS,
                    ValidationError(
                        message=_("The two accounts shouldn't be the same."),
                        code="invalid",
                    ),
                )
            if from_account.currency != to_account.currency and not rate:
                message = _(
                    "You need to specify exchange rate if the "
                    "two accounts are of different currencies."
                )
                self.add_error(
                    NON_FIELD_ERRORS, ValidationError(message=message, code="required")
                )

        return cleaned_data
