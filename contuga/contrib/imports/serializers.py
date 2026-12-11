from django.utils.translation import gettext as _
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from contuga.contrib.accounts.models import Account
from contuga.serializers import OwnedRelationsMixin

from . import forms, parsing
from .models import ImportBatch


class ImportBatchSerializer(
    OwnedRelationsMixin, serializers.HyperlinkedModelSerializer
):
    file = serializers.FileField(
        write_only=True, help_text="The statement: a CSV file up to 2 MB."
    )
    rows = serializers.JSONField(
        read_only=True,
        help_text=(
            "While a draft: every row with its state (new, duplicate, "
            "maybe_entered, transfer, skipped or error), the category id its "
            "rule suggests, and the transfer it may belong to."
        ),
    )
    missing = serializers.SerializerMethodField(
        help_text="What has to be set with the mapping action before the rows "
        "can be read."
    )
    undo_until = serializers.DateTimeField(read_only=True, allow_null=True)
    can_undo = serializers.BooleanField(read_only=True)

    class Meta:
        model = ImportBatch
        fields = (
            "url",
            "account",
            "file",
            "file_name",
            "status",
            "mapping",
            "missing",
            "rows",
            "warnings",
            "counts",
            "created_at",
            "imported_at",
            "undone_at",
            "undo_until",
            "can_undo",
        )
        read_only_fields = (
            "file_name",
            "status",
            "mapping",
            "warnings",
            "counts",
            "imported_at",
            "undone_at",
        )
        extra_kwargs = {"url": {"view_name": "import-detail"}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            self.fields["account"].queryset = Account.objects.active(owner=request.user)

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_missing(self, batch):
        if batch.status != ImportBatch.DRAFT:
            return []
        return [
            str(item) for item in parsing.Mapping.from_dict(batch.mapping).missing()
        ]


class MappingSerializer(serializers.Serializer):
    """Column numbers count from 0, in the header row."""

    header_row = serializers.IntegerField(min_value=0, help_text="Counts from 0.")
    date = serializers.IntegerField(min_value=0)
    description = serializers.ListField(
        child=serializers.IntegerField(min_value=0), allow_empty=False
    )
    amount = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    debit = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    credit = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    reference = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    currency = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    fee = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    balance = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    status = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    status_values = serializers.ListField(child=serializers.CharField(), required=False)
    product = serializers.IntegerField(min_value=0, required=False, allow_null=True)
    product_value = serializers.CharField(required=False, allow_blank=True)
    date_format = serializers.ChoiceField(choices=parsing.DATE_FORMATS)
    decimal_separator = serializers.ChoiceField(choices=[".", ","], default=".")
    inverted = serializers.BooleanField(default=False)

    def validate(self, data):
        table = self.context["table"]
        if data["header_row"] >= len(table.rows):
            raise serializers.ValidationError(
                {"header_row": _("The file has fewer lines.")}
            )
        width = max(len(row) for row in table.rows)
        columns = [
            data[key] for key in forms.SINGLE_COLUMNS if data.get(key) is not None
        ]
        columns += data["description"]
        if any(column >= width for column in columns):
            raise serializers.ValidationError(
                _("The file has %(count)d columns.") % {"count": width}
            )
        if len(set(columns)) != len(columns):
            raise serializers.ValidationError(_("A column is chosen twice."))
        has_amount = data.get("amount") is not None
        has_debit_credit = (
            data.get("debit") is not None or data.get("credit") is not None
        )
        if has_amount == has_debit_credit:
            raise serializers.ValidationError(
                _("Choose either an amount column, or debit and credit columns.")
            )
        return data


class CommitRowSerializer(serializers.Serializer):
    index = serializers.IntegerField(min_value=0, help_text="The row's position.")
    include = serializers.BooleanField()
    category = serializers.UUIDField(required=False, allow_null=True)
    link = serializers.BooleanField(
        default=False, help_text="Link as a transfer, when the row may be one."
    )


class CommitSerializer(serializers.Serializer):
    rows = CommitRowSerializer(
        many=True,
        required=False,
        help_text="Changes to the preview; other rows are imported as " "suggested.",
    )
    tag = serializers.CharField(
        required=False, allow_blank=True, max_length=254, help_text="Added to all."
    )
