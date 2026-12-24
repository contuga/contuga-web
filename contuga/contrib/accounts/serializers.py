from rest_framework import serializers

from contuga.serializers import OwnedRelationsMixin

from .models import Account


class AccountSerializer(OwnedRelationsMixin, serializers.HyperlinkedModelSerializer):
    class Meta:
        model = Account
        fields = "__all__"
        extra_kwargs = {
            "owner": {"read_only": True},
            "balance": {"read_only": True},
            "portfolio": {"view_name": "portfolio-detail"},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        request = self.context.get("request")

        if request and request.method in ("PUT", "PATCH"):
            self.fields["currency"].read_only = True
