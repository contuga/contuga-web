from rest_framework import serializers

from contuga.serializers import OwnedRelationsMixin

from .models import Settings


class SettingsSerializer(OwnedRelationsMixin, serializers.HyperlinkedModelSerializer):
    user = serializers.HyperlinkedRelatedField(read_only=True, view_name="user-detail")

    class Meta:
        model = Settings
        fields = "__all__"

    def validate_receipt_provider(self, value):
        if value and (
            self.instance is None
            or not self.instance.user.ai_credentials.filter(provider=value).exists()
        ):
            raise serializers.ValidationError(
                "Add an API key for this provider before enabling it."
            )
        return value
