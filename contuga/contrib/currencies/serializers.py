from rest_framework import serializers

from .models import Currency, ExchangeRate


class CurrencySerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = Currency
        fields = "__all__"
        extra_kwargs = {"author": {"read_only": True}}


class ExchangeRateSerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = ExchangeRate
        fields = ("url", "code", "date", "rate")
        extra_kwargs = {"url": {"view_name": "exchange-rate-detail"}}
