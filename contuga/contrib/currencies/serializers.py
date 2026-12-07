from django.utils.translation import gettext_lazy as _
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
        fields = "__all__"
        extra_kwargs = {
            "author": {"read_only": True},
            "url": {"view_name": "exchange-rate-detail"},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        request = self.context.get("request")

        if request and request.user.is_authenticated:
            currencies = Currency.objects.filter(author=request.user)
            self.fields["from_currency"].queryset = currencies
            self.fields["to_currency"].queryset = currencies

    def validate(self, attrs):
        from_currency = attrs.get(
            "from_currency", getattr(self.instance, "from_currency", None)
        )
        to_currency = attrs.get(
            "to_currency", getattr(self.instance, "to_currency", None)
        )

        if from_currency == to_currency:
            raise serializers.ValidationError(
                {"to_currency": _("Choose a different currency.")}
            )

        return attrs
