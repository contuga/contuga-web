from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from contuga.contrib.ai import constants

from . import models, services


class AIProviderCredentialSerializer(serializers.ModelSerializer):
    api_key = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        style={"input_type": "password"},
    )
    masked_key = serializers.CharField(read_only=True)

    class Meta:
        model = models.AIProviderCredential
        fields = (
            "id",
            "provider",
            "api_key",
            "masked_key",
            "model",
            "base_url",
            "last_verified_at",
        )
        read_only_fields = ("id", "last_verified_at")

    def validate_provider(self, value):
        if self.instance is not None and value != self.instance.provider:
            raise serializers.ValidationError("The provider cannot be changed.")
        return value

    def validate(self, attrs):
        # Verification and encryption live in the service layer so the form
        # and the API can't drift. Nothing is saved until create()/update().
        user = self.context["request"].user
        provider = attrs.get("provider") or (
            self.instance.provider if self.instance else None
        )
        if provider not in constants.PROVIDERS:
            raise serializers.ValidationError({"provider": "This field is required."})

        if (
            self.instance is None
            and models.AIProviderCredential.objects.filter(
                user=user, provider=provider
            ).exists()
        ):
            raise serializers.ValidationError(
                {"provider": "A credential for this provider already exists."}
            )

        instance = self.instance
        try:
            self._prepared = services.prepare_credential(
                user=user,
                provider=provider,
                api_key=attrs.get("api_key", ""),
                model=attrs.get("model", instance.model if instance else ""),
                base_url=attrs.get("base_url", instance.base_url if instance else ""),
                instance=instance,
            )
        except DjangoValidationError as e:
            raise serializers.ValidationError(
                e.message_dict if hasattr(e, "error_dict") else e.messages
            )
        return attrs

    def create(self, validated_data):
        self._prepared.save()
        return self._prepared

    def update(self, instance, validated_data):
        self._prepared.save()
        return self._prepared
