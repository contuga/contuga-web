from rest_framework import serializers

from contuga.contrib.currencies.models import Currency

from .models import Settings


class SettingsSerializer(serializers.HyperlinkedModelSerializer):
    user = serializers.HyperlinkedRelatedField(read_only=True, view_name="user-detail")

    class Meta:
        model = Settings
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        request = self.context.get("request")

        if request and request.user.is_authenticated:
            self.fields["base_currency"].queryset = Currency.objects.filter(
                author=request.user
            )

    def validate_receipt_provider(self, value):
        if value and (
            self.instance is None
            or not self.instance.user.ai_credentials.filter(provider=value).exists()
        ):
            raise serializers.ValidationError(
                "Add an API key for this provider before enabling it."
            )
        return value
