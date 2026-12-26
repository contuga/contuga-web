from datetime import UTC, datetime, time

from django import forms
from django.utils.translation import gettext_lazy as _
from django_filters import filters, filterset

from contuga.contrib.accounts import models as account_models
from contuga.contrib.categories import models as category_models

from .forms import TransactionFilterForm
from .models import Transaction


def category_queryset(request):
    if request is None:
        return category_models.Category.objects.none()
    return category_models.Category.objects.filter(author=request.user)


def account_queryset(request):
    if request is None:
        return account_models.Account.objects.none()
    return account_models.Account.objects.filter(owner=request.user)


LOOKUP_CHOICES = (
    ("exact", _("Equals")),
    ("gt", _("Greater than")),
    ("lt", _("Less than")),
)
ORDERING_FIELDS = (
    ("amount", "amount"),
    ("date", "date"),
    ("created_at", "created_at"),
    ("updated_at", "updated_at"),
)
ORDERING_LABELS = {
    "amount": _("Amount"),
    "date": _("Date"),
    "created_at": _("Creation date"),
    "updated_at": _("Last updated"),
}


class TransactionFilterSet(filterset.FilterSet):
    account = filters.ModelChoiceFilter(queryset=account_queryset)
    category = filters.ModelChoiceFilter(queryset=category_queryset)
    tags = filters.CharFilter(method="filter_by_tags")
    date = filters.CharFilter(method="filter_by_calendar_date_range")
    created_at = filters.CharFilter(method="filter_by_date_range")
    updated_at = filters.CharFilter(method="filter_by_date_range")
    ordering = filters.OrderingFilter(
        fields=ORDERING_FIELDS, field_labels=ORDERING_LABELS, label=_("Ordering")
    )
    min_amount = filters.NumberFilter(
        field_name="amount", lookup_expr="gte", label=_("Minimum amount")
    )
    max_amount = filters.NumberFilter(
        field_name="amount", lookup_expr="lte", label=_("Maximum amount")
    )
    description = filters.CharFilter(lookup_expr="icontains", label=_("Description"))
    # Linked from an import's page; not in the filter form.
    import_batch = filters.NumberFilter()

    class Meta:
        model = Transaction
        fields = ("type",)
        form = TransactionFilterForm

    def filter_by_tags(self, queryset, field_name, tags):
        if self.form.is_valid():
            tag_values = [tag["value"] for tag in tags]

            # A subquery, because joining the tags repeats a transaction for each
            # tag that matches, and its amount would be added up as often.
            tagged = Transaction.objects.filter(
                **{"author": self.request.user, f"{field_name}__name__in": tag_values}
            )
            queryset = queryset.filter(pk__in=tagged.values("pk"))

        return queryset

    def filter_by_calendar_date_range(self, queryset, name, value):
        if self.form.is_valid():
            start_date, end_date = value.split(" - ")
            date_field = forms.DateField()

            queryset = queryset.filter(
                **{
                    "author": self.request.user,
                    f"{name}__gte": date_field.clean(start_date),
                    f"{name}__lte": date_field.clean(end_date),
                }
            )

        return queryset

    def filter_by_date_range(self, queryset, name, value):
        if self.form.is_valid():
            start_date, end_date = value.split(" - ")
            date_field = forms.DateField()
            start_datetime = datetime.combine(
                date=date_field.clean(start_date), time=time.min, tzinfo=UTC
            )
            end_datetime = datetime.combine(
                date=date_field.clean(end_date), time=time.max, tzinfo=UTC
            )

            queryset = queryset.filter(
                **{
                    "author": self.request.user,
                    f"{name}__gte": start_datetime,
                    f"{name}__lte": end_datetime,
                }
            )

        return queryset
