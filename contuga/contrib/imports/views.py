from django.contrib import messages
from django.contrib.auth import mixins
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import generic
from drf_spectacular.utils import extend_schema
from rest_framework import exceptions
from rest_framework import mixins as mixins_drf
from rest_framework import permissions
from rest_framework import serializers as drf_serializers
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from contuga.contrib.categories import constants as category_constants
from contuga.contrib.categories.models import Category
from contuga.contrib.transactions.constants import EXPENDITURE, INCOME

from . import forms, parsing, serializers, services
from .models import ImportBatch

SAMPLE_ROWS = 10


class BatchMixin(mixins.LoginRequiredMixin):
    """The user's own batch, in one of the given statuses."""

    statuses = (ImportBatch.DRAFT,)

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.batch = get_object_or_404(
            ImportBatch.objects.select_related("account__currency"),
            pk=kwargs["pk"],
            author=request.user,
        )
        if self.batch.status not in self.statuses:
            return redirect(self.batch)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return super().get_context_data(batch=self.batch, **kwargs)


class ImportListView(mixins.LoginRequiredMixin, generic.ListView):
    template_name = "imports/import_list.html"
    context_object_name = "batches"
    paginate_by = 20

    def get_queryset(self):
        return (
            ImportBatch.objects.filter(author=self.request.user)
            .exclude(status=ImportBatch.DRAFT)
            .select_related("account")
            .defer("table", "rows")
        )


class ImportUploadView(mixins.LoginRequiredMixin, generic.FormView):
    template_name = "imports/import_upload.html"
    form_class = forms.UploadForm

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def get_initial(self):
        return {"account": self.request.GET.get("account")}

    def form_valid(self, form):
        try:
            batch = services.start(
                self.request.user,
                form.cleaned_data["account"],
                form.cleaned_data["file"],
            )
        except parsing.ParseError as error:
            form.add_error("file", str(error))
            return self.form_invalid(form)
        except services.RateLimited:
            form.add_error(None, _("Too many imports. Please try again later."))
            return self.form_invalid(form)
        if batch.rows:
            return redirect("imports:preview", pk=batch.pk)
        return redirect("imports:mapping", pk=batch.pk)


class ImportMappingView(BatchMixin, generic.FormView):
    template_name = "imports/import_mapping.html"
    form_class = forms.MappingForm

    def get_form_kwargs(self):
        if not self.batch.table:
            # A synced draft has no columns.
            raise Http404
        return {**super().get_form_kwargs(), "table": services.get_table(self.batch)}

    def get_initial(self):
        return forms.MappingForm.initial_from(services.get_mapping(self.batch))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        mapping = services.get_mapping(self.batch)
        table = self.batch.table
        rows = [
            row
            for _line, row in parsing.data_rows(
                services.get_table(self.batch), mapping.header_row
            )
        ]
        context["header"] = table[mapping.header_row] if table else []
        context["sample"] = rows[:SAMPLE_ROWS]
        if mapping.date is not None:
            dates = [parsing.cell(row, mapping.date) for row in rows]
            context["dates_are_ambiguous"] = len(parsing.date_formats(dates)) > 1
        return context

    def form_valid(self, form):
        mapping = form.mapping(preset=services.get_mapping(self.batch).preset)
        services.prepare(self.batch, mapping)
        return redirect("imports:preview", pk=self.batch.pk)


class ImportPreviewView(BatchMixin, generic.TemplateView):
    template_name = "imports/import_preview.html"

    def get(self, request, *args, **kwargs):
        if not self.batch.rows:
            return redirect("imports:mapping", pk=self.batch.pk)
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        categories = list(Category.objects.filter(author=self.request.user))
        context["categories"] = {
            transaction_type: [
                category
                for category in categories
                if category.transaction_type
                in (transaction_type, category_constants.ALL)
            ]
            for transaction_type in (INCOME, EXPENDITURE)
        }
        context["rows"] = list(enumerate(self.batch.rows))
        context["importable"] = sum(
            1 for row in self.batch.rows if services.importable(row)
        )
        return context

    def post(self, request, *args, **kwargs):
        choices = {
            index: (
                f"include_{index}" in request.POST,
                request.POST.get(f"category_{index}") or None,
                f"link_{index}" in request.POST,
            )
            for index, row in enumerate(self.batch.rows)
            if services.importable(row)
        }
        try:
            created = services.commit(self.batch, choices, request.POST.get("tag", ""))
        except ValueError:
            return redirect(self.batch)
        messages.success(
            request,
            ngettext(
                "%(count)d transaction was imported.",
                "%(count)d transactions were imported.",
                len(created),
            )
            % {"count": len(created)},
        )
        return redirect(self.batch)


class ImportDetailView(BatchMixin, generic.TemplateView):
    template_name = "imports/import_detail.html"
    statuses = (ImportBatch.IMPORTED, ImportBatch.UNDONE)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["transactions_url"] = (
            f"{reverse('transactions:list')}?import_batch={self.batch.pk}"
        )
        return context


class ImportUndoView(BatchMixin, generic.TemplateView):
    template_name = "imports/import_undo.html"
    statuses = (ImportBatch.IMPORTED,)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["changed"] = services.changed_since_import(self.batch)
        context["count"] = self.batch.transactions.count()
        return context

    def post(self, request, *args, **kwargs):
        try:
            deleted = services.undo(self.batch)
        except ValueError:
            messages.error(request, _("This import can no longer be undone."))
            return redirect(self.batch)
        messages.success(
            request,
            ngettext(
                "The import was undone: %(count)d transaction was deleted.",
                "The import was undone: %(count)d transactions were deleted.",
                deleted,
            )
            % {"count": deleted},
        )
        return redirect(self.batch)


class ImportBatchViewSet(
    mixins_drf.CreateModelMixin,
    mixins_drf.ListModelMixin,
    mixins_drf.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Bank statement imports. Create one by uploading a CSV file for an
    account; it starts as a draft with every row read and marked. Set the
    columns with mapping when they couldn't be guessed, then commit."""

    serializer_class = serializers.ImportBatchSerializer
    permission_classes = (permissions.IsAuthenticated,)
    parser_classes = (MultiPartParser, FormParser, JSONParser)

    def get_queryset(self):
        # drf-spectacular introspects views with an anonymous user.
        if getattr(self, "swagger_fake_view", False):
            return ImportBatch.objects.none()
        return ImportBatch.objects.filter(author=self.request.user).select_related(
            "account__currency"
        )

    def perform_create(self, serializer):
        data = serializer.validated_data
        try:
            serializer.instance = services.start(
                self.request.user, data["account"], data["file"]
            )
        except parsing.ParseError as error:
            raise drf_serializers.ValidationError({"file": [str(error)]})
        except services.RateLimited:
            raise exceptions.Throttled()

    def get_draft(self):
        batch = self.get_object()
        if batch.status != ImportBatch.DRAFT:
            raise drf_serializers.ValidationError(_("Only a draft can be changed."))
        return batch

    def respond(self, batch):
        return Response(self.get_serializer(batch).data)

    @extend_schema(
        request=serializers.MappingSerializer,
        responses=serializers.ImportBatchSerializer,
    )
    @action(detail=True, methods=["post"])
    def mapping(self, request, pk=None):
        """Which column holds what; the rows are read again."""
        batch = self.get_draft()
        params = serializers.MappingSerializer(
            data=request.data, context={"table": services.get_table(batch)}
        )
        params.is_valid(raise_exception=True)
        mapping = parsing.Mapping(
            **params.validated_data, preset=services.get_mapping(batch).preset
        )
        return self.respond(services.prepare(batch, mapping))

    @extend_schema(
        request=serializers.CommitSerializer,
        responses=serializers.ImportBatchSerializer,
    )
    @action(detail=True, methods=["post"])
    def commit(self, request, pk=None):
        """Imports the rows."""
        batch = self.get_draft()
        if not batch.rows:
            raise drf_serializers.ValidationError(_("Choose the columns first."))
        params = serializers.CommitSerializer(data=request.data)
        params.is_valid(raise_exception=True)
        choices = {
            row["index"]: (
                row["include"],
                str(row["category"]) if row.get("category") else None,
                row["link"],
            )
            for row in params.validated_data.get("rows", [])
        }
        try:
            services.commit(batch, choices, params.validated_data.get("tag", ""))
        except ValueError as error:
            raise drf_serializers.ValidationError(str(error))
        batch.refresh_from_db()
        return self.respond(batch)

    @extend_schema(request=None, responses=serializers.ImportBatchSerializer)
    @action(detail=True, methods=["post"])
    def undo(self, request, pk=None):
        """Deletes the import's transactions, within 30 days."""
        batch = self.get_object()
        try:
            services.undo(batch)
        except ValueError:
            raise drf_serializers.ValidationError(
                _("This import can no longer be undone.")
            )
        batch.refresh_from_db()
        return self.respond(batch)
