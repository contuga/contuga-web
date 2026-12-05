from drf_spectacular.utils import extend_schema_serializer
from rest_framework import serializers


class CurrencySerializer(serializers.Serializer):
    name = serializers.CharField(max_length=254)
    code = serializers.CharField(max_length=3)


class ReportItemSerializer(serializers.Serializer):
    day = serializers.IntegerField(required=False)
    month = serializers.IntegerField()
    year = serializers.IntegerField()
    income = serializers.DecimalField(max_digits=14, decimal_places=2)
    expenditures = serializers.DecimalField(max_digits=14, decimal_places=2)
    balance = serializers.DecimalField(max_digits=14, decimal_places=2, required=False)


class ReportsSerializer(serializers.Serializer):
    pk = serializers.UUIDField()
    name = serializers.CharField()
    currency = CurrencySerializer()
    reports = ReportItemSerializer(many=True)


# The analytics list isn't paginated, but keeps the same envelope as the
# paginated endpoints. many=False stops drf-spectacular wrapping it in an array.
@extend_schema_serializer(many=False)
class ReportsListSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = ReportsSerializer(many=True)
