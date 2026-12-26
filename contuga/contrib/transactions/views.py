import json
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import mixins
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, DecimalField, F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.http import (
    FileResponse,
    Http404,
    HttpResponseRedirect,
    JsonResponse,
    QueryDict,
    StreamingHttpResponse,
)
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.translation import ngettext
from django.views import generic
from rest_framework import permissions, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from contuga import views
from contuga.contrib.accounts import models as account_models
from contuga.contrib.categories import constants as category_constants
from contuga.contrib.categories.models import Category, CategoryRule
from contuga.contrib.receipts import parsing
from contuga.contrib.receipts.storage import RECEIPT_EXTENSIONS, receipt_extension
from contuga.mixins import OnlyAuthoredByCurrentUserMixin, SettingsMixin

from . import constants, export, filters, forms, models, serializers
from .mixins import BaseTransactionFormViewMixin, GroupedCategoriesMixin


class TransactionCreateView(
    BaseTransactionFormViewMixin,
    GroupedCategoriesMixin,
    SettingsMixin,
    mixins.LoginRequiredMixin,
    generic.CreateView,
):
    model = models.Transaction
    form_class = forms.TransactionForm

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()

        kwargs["user"] = self.request.user
        if self.source:
            # The form offers the categories for its instance's type.
            kwargs["instance"] = models.Transaction(type=self.source.type)

        return kwargs

    def form_valid(self, form):
        form.instance.author = self.request.user
        self.object = form.save()
        return HttpResponseRedirect(self.get_success_url())

    @cached_property
    def source(self):
        """The transaction to repeat, from ?repeat=. Only fills in the form."""
        pk = self.request.GET.get("repeat")
        if not pk or self.request.method != "GET":
            return None

        try:
            source = get_object_or_404(
                models.Transaction, pk=pk, author=self.request.user
            )
        except ValidationError:
            raise Http404
        if source.is_part_of_transfer:
            raise Http404
        return source

    def get_initial(self):
        initial = self.initial.copy()

        initial["category"] = self.settings.default_expenditures_category
        initial["account"] = self.settings.default_account

        if self.source:
            initial.update(
                amount=self.source.amount,
                category=self.source.category,
                description=self.source.description,
                tags=json.dumps(
                    [{"value": tag.name} for tag in self.source.tags.all()],
                    ensure_ascii=False,
                ),
            )
            if self.source.account.is_active:
                initial["account"] = self.source.account

        return initial


class TransactionListView(
    BaseTransactionFormViewMixin,
    GroupedCategoriesMixin,
    OnlyAuthoredByCurrentUserMixin,
    SettingsMixin,
    mixins.LoginRequiredMixin,
    views.FilteredListView,
):
    model = models.Transaction
    filterset_class = filters.TransactionFilterSet

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                "income_counterpart", "category", "account", "account__currency"
            )
            .prefetch_related("tags")
        )

    def get_paginate_by(self, queryset):
        return self.settings.transactions_per_page

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        initial = self.get_create_form_initial()
        form = forms.TransactionForm(user=self.request.user, initial=initial)
        context["create_form"] = form
        context["bulk_categories"] = Category.objects.filter(author=self.request.user)
        context["panel_filter_count"] = sum(
            bool(self.request.GET.get(name))
            for name in self.filterset.form.fields
            if name not in ("description", "ordering")
        )

        # context["object_list"] cannot be used due to the pagination which makes
        # the use of order_by impossible. Cannot reorder a query once a slice has been taken.
        queryset = self.get_queryset()
        context["filter_statistics"] = self.get_filter_statistics(
            queryset, context.get("paginator")
        )

        return context

    def get_create_form_initial(self):
        return {
            "category": self.settings.default_expenditures_category,
            "account": self.settings.default_account,
        }

    def get_filter_statistics(self, queryset, paginator):
        currency_statistics = (
            queryset.values("account__currency")
            .annotate(
                currency=F("account__currency__name"),
                income=Coalesce(
                    Sum("amount", filter=Q(type="income")),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(),
                ),
                expenditure=Coalesce(
                    Sum("amount", filter=Q(type="expenditure")),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(),
                ),
                balance=Coalesce(
                    Sum("amount", filter=Q(type="income")),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(),
                )
                - Coalesce(
                    Sum("amount", filter=Q(type="expenditure")),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(),
                ),
                count=Count("pk"),
            )
            .values("currency", "income", "expenditure", "balance", "count")
            .order_by("currency")
        )

        return {
            "transaction_count": paginator.count,
            "currency_count": len(currency_statistics),
            "currency_statistics": currency_statistics,
        }


class TransactionBulkUpdateView(mixins.LoginRequiredMixin, generic.View):
    """Changes the transactions ticked in the list, then returns to it."""

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        form = forms.BulkUpdateForm(request.user, request.POST)

        if form.is_valid():
            changed, skipped = form.save()
            if changed:
                messages.success(
                    request,
                    ngettext(
                        "%(count)d transaction changed.",
                        "%(count)d transactions changed.",
                        changed,
                    )
                    % {"count": changed},
                )
            if skipped:
                messages.warning(
                    request,
                    ngettext(
                        "The category isn't for the type of %(count)d transaction, "
                        "which kept its own.",
                        "The category isn't for the type of %(count)d transactions, "
                        "which kept their own.",
                        skipped,
                    )
                    % {"count": skipped},
                )
        else:
            for errors in form.errors.values():
                messages.error(request, errors[0])

        # Only the query comes from the form, so this can't lead to another site.
        query = QueryDict(request.POST.get("query", "")).urlencode()
        url = reverse("transactions:list")
        return redirect(f"{url}?{query}" if query else url)


class TransactionDetailView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.DetailView
):
    model = models.Transaction

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related(
                "income_counterpart", "account", "category", "account__currency"
            )
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["rule_query"] = self.rule_query()
        return context

    def rule_query(self):
        """Prefills a category rule that categorises transactions like this one."""
        query = QueryDict(mutable=True)
        query["pattern"] = self.object.description.strip()[
            : CategoryRule._meta.get_field("pattern").max_length
        ]
        query["transaction_type"] = self.object.type
        if self.object.category_id:
            query["category"] = self.object.category_id
        query.setlist("tags", [tag.pk for tag in self.object.tags.all()])
        return query.urlencode()


class TransactionReceiptView(
    OnlyAuthoredByCurrentUserMixin,
    mixins.LoginRequiredMixin,
    generic.detail.BaseDetailView,
):
    model = models.Transaction

    def get(self, request, *args, **kwargs):
        transaction = self.get_object()

        if not transaction.receipt:
            raise Http404

        # The content type comes from the stored extension, which was chosen
        # from the detected kind when the receipt was saved.
        ext = receipt_extension(transaction.receipt.name)
        try:
            content_type, inline = RECEIPT_EXTENSIONS[ext]
        except KeyError:
            raise Http404

        try:
            file = transaction.receipt.open("rb")
        except FileNotFoundError:
            raise Http404

        response = FileResponse(
            file,
            content_type=content_type,
            as_attachment=not inline,
            filename=f"receipt.{ext}",
        )
        if inline:
            response["Content-Disposition"] = "inline"
        else:
            # A PDF or text file is downloaded, never rendered in the app's
            # origin. If a browser renders it anyway, the sandbox blocks
            # scripts, forms and same-origin access.
            response["Content-Security-Policy"] = "sandbox"
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, max-age=3600"
        return response


class TransactionUpdateView(
    BaseTransactionFormViewMixin,
    GroupedCategoriesMixin,
    OnlyAuthoredByCurrentUserMixin,
    SettingsMixin,
    mixins.LoginRequiredMixin,
    generic.UpdateView,
):
    model = models.Transaction
    form_class = forms.TransactionForm
    template_name = "transactions/transaction_update_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()

        kwargs["user"] = self.request.user

        return kwargs

    def form_valid(self, form):
        form.instance.author = self.request.user
        self.object = form.save()
        return HttpResponseRedirect(self.get_success_url())

    def get_initial(self):
        initial = self.initial.copy()
        tags = [tag.name for tag in self.object.tags.all()]
        initial["tags"] = ", ".join(tags)

        return initial


class TransactionDeleteView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, generic.DeleteView
):
    model = models.Transaction
    success_url = reverse_lazy("transactions:list")


class InternalTransferFormView(mixins.LoginRequiredMixin, generic.FormView):
    template_name = "transactions/internal_transfer_form.html"
    form_class = forms.InternalTransferForm
    success_url = reverse_lazy("transactions:internal_transfer_success")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    @transaction.atomic
    def form_valid(self, form):
        cleaned_data = form.cleaned_data
        from_account = cleaned_data.get("from_account")
        to_account = cleaned_data.get("to_account")
        amount = cleaned_data.get("amount")
        description = cleaned_data.get("description")
        date = cleaned_data.get("date") or timezone.localdate()

        session = self.request.session

        expenditure = models.Transaction.objects.create(
            type=constants.EXPENDITURE,
            amount=amount,
            author=self.request.user,
            account=from_account,
            description=description,
            date=date,
        )

        session["expenditure"] = {
            "amount": str(expenditure.amount),
            "currency": expenditure.currency.representation,
            "url": expenditure.get_absolute_url(),
            "account": {
                "name": expenditure.account.name,
                "url": expenditure.account.get_absolute_url(),
            },
        }

        if from_account.currency != to_account.currency:
            amount = amount * cleaned_data.get("rate")

        income = models.Transaction.objects.create(
            type=constants.INCOME,
            amount=amount,
            author=self.request.user,
            account=to_account,
            description=description,
            date=date,
            expenditure_counterpart=expenditure,
        )

        session["income"] = {
            "amount": str(income.amount),
            "currency": income.currency.representation,
            "url": income.get_absolute_url(),
            "account": {
                "name": income.account.name,
                "url": income.account.get_absolute_url(),
            },
        }

        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        accounts = (
            account_models.Account.objects.active()
            .filter(owner=self.request.user)
            .select_related("currency")
        )
        accounts_dict = {
            str(account.pk): account.currency.representation for account in accounts
        }
        context["accounts"] = json.dumps(accounts_dict)

        return context


class InternalTransferSuccessView(mixins.LoginRequiredMixin, generic.TemplateView):
    template_name = "transactions/internal_transfer_success.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        session = self.request.session
        context.update(
            {"expenditure": session.get("expenditure"), "income": session.get("income")}
        )
        self.delete_session_data()
        return context

    def delete_session_data(self):
        session = self.request.session

        if session.get("expenditure"):
            del session["expenditure"]

        if session.get("income"):
            del session["income"]

    def get(self, request, *args, **kwargs):
        context = self.get_context_data(**kwargs)
        if context.get("expenditure") and context.get("income"):
            return self.render_to_response(context)
        else:
            return redirect("transactions:internal_transfer_form")


class ReceiptParseView(mixins.LoginRequiredMixin, generic.View):
    """Reads an uploaded receipt (photo, PDF or text file) and returns
    suggested form values.

    Stateless: the receipt is not stored. CSRF protection applies.
    """

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        try:
            data = parsing.parse_receipt(request.user, request.FILES.get("receipt"))
        except Exception as e:
            status, body = parsing.error_payload(e)
            return JsonResponse(body, status=status)
        return JsonResponse(data)


class TransactionExportView(
    OnlyAuthoredByCurrentUserMixin, mixins.LoginRequiredMixin, views.FilteredListView
):
    """The transactions matching the list's filters, as a CSV file."""

    model = models.Transaction
    filterset_class = filters.TransactionFilterSet

    def get(self, request, *args, **kwargs):
        transactions = (
            self.get_queryset()
            .select_related(
                "category",
                "account__currency",
                "income_counterpart",
                "expenditure_counterpart",
            )
            .prefetch_related("tags")
            .order_by("date", "created_at")
        )
        filename = f"transactions-{timezone.localdate().isoformat()}.csv"

        return StreamingHttpResponse(
            export.csv_rows(transactions),
            content_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )


class TransactionViewSet(OnlyAuthoredByCurrentUserMixin, viewsets.ModelViewSet):
    serializer_class = serializers.TransactionSerializer
    http_method_names = ("get", "post", "put", "patch", "delete")

    def get_permissions(self):
        permission_classes = super().get_permissions()
        permission_classes.append(permissions.IsAuthenticated())
        return permission_classes

    def get_queryset(self):
        # drf-spectacular introspects views with an anonymous user
        if getattr(self, "swagger_fake_view", False):
            return models.Transaction.objects.none()
        return models.Transaction.objects.filter(author=self.request.user)

    def get_serializer(self, *args, **kwargs):
        serializer = super().get_serializer(*args, **kwargs)
        if getattr(self, "swagger_fake_view", False):
            return serializer
        if self.request.method in ("POST", "PUT", "PATCH"):
            category_field = serializer.fields["category"]

            queryset = category_field.queryset.filter(author=self.request.user)

            if self.request.data.get("type") == constants.INCOME:
                category_field.queryset = queryset.filter(
                    transaction_type__in=[
                        category_constants.ALL,
                        category_constants.INCOME,
                    ]
                )
            else:
                category_field.queryset = queryset.filter(
                    transaction_type__in=[
                        category_constants.ALL,
                        category_constants.EXPENDITURE,
                    ]
                )
        return serializer

    def perform_create(self, serializer):
        serializer.save(author=self.request.user)

    @action(
        detail=False,
        methods=["post"],
        url_path="parse-receipt",
        parser_classes=[MultiPartParser],
    )
    def parse_receipt(self, request):
        try:
            data = parsing.parse_receipt(request.user, request.FILES.get("receipt"))
        except Exception as e:
            status, body = parsing.error_payload(e)
            return Response(body, status=status)
        return Response(data)
