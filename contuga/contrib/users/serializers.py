from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

UserModel = get_user_model()


class UserSerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = UserModel
        fields = ("url", "email", "password", "last_login", "date_joined")
        extra_kwargs = {"password": {"write_only": True}}

    def validate(self, attrs):
        # The password is also compared with the email, so both are needed.
        try:
            validate_password(attrs["password"], UserModel(email=attrs["email"]))
        except ValidationError as error:
            raise serializers.ValidationError({"password": error.messages})
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        instance = self.Meta.model(**validated_data)
        instance.set_password(password)
        instance.save()
        return instance


class UserUpdateSerializer(serializers.HyperlinkedModelSerializer):
    current_password = serializers.CharField(max_length=128, write_only=True)
    new_password = serializers.CharField(max_length=128, write_only=True)

    class Meta:
        model = UserModel
        fields = (
            "url",
            "email",
            "last_login",
            "date_joined",
            "current_password",
            "new_password",
        )
        extra_kwargs = {"email": {"read_only": True}}

    def validate(self, attrs):
        # A PATCH doesn't check for missing fields.
        missing = {"current_password", "new_password"} - attrs.keys()
        if missing:
            message = self.fields["new_password"].error_messages["required"]
            raise serializers.ValidationError({name: message for name in missing})
        return attrs

    def validate_new_password(self, value):
        validate_password(value, self.instance)
        return value

    def update(self, instance, validated_data):
        new_password = validated_data["new_password"]
        instance.set_password(new_password)
        instance.save()
        return instance

    def validate_current_password(self, value):
        if not self.instance.check_password(value):
            message = _("Invalid current password")
            raise serializers.ValidationError({"current_password": message})
        return value
