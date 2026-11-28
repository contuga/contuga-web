from django.urls import reverse
from rest_framework import serializers

from .models import Transaction


class TransactionSerializer(serializers.HyperlinkedModelSerializer):
    receipt_url = serializers.SerializerMethodField()

    class Meta:
        model = Transaction
        exclude = ("receipt",)
        extra_kwargs = {"author": {"read_only": True}, "tags": {"required": False}}

    def get_receipt_url(self, obj):
        if not obj.receipt:
            return None

        url = reverse("transactions:receipt", args=[obj.pk])
        request = self.context.get("request")
        return request.build_absolute_uri(url) if request else url
