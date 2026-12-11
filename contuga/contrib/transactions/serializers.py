from django.urls import reverse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from contuga.serializers import OwnedRelationsMixin

from .models import Transaction


class TransactionSerializer(
    OwnedRelationsMixin, serializers.HyperlinkedModelSerializer
):
    receipt_url = serializers.SerializerMethodField()

    class Meta:
        model = Transaction
        exclude = ("receipt", "import_batch", "import_fingerprint")
        extra_kwargs = {"author": {"read_only": True}, "tags": {"required": False}}

    @extend_schema_field(OpenApiTypes.URI)
    def get_receipt_url(self, obj):
        if not obj.receipt:
            return None

        url = reverse("transactions:receipt", args=[obj.pk])
        request = self.context.get("request")
        return request.build_absolute_uri(url) if request else url
