from copy import copy

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from contuga.serializers import OwnedRelationsMixin

from . import constants
from .models import Category, CategoryRule


class CategorySerializer(OwnedRelationsMixin, serializers.HyperlinkedModelSerializer):
    class Meta:
        model = Category
        fields = "__all__"
        extra_kwargs = {"author": {"read_only": True}}

    def validate_transaction_type(self, transaction_type):
        if not self.instance or transaction_type == constants.ALL:
            return transaction_type
        else:
            other_usages = self.instance.transactions.exclude(type=transaction_type)

            if other_usages:
                if transaction_type == constants.EXPENDITURE:
                    other_type = _("Income")
                else:
                    other_type = _("Expenditure")
                message = _(
                    f"This category is still used for transactions of type {other_type}. "
                    "Please, fix all transactions before changing the category type."
                )

                raise serializers.ValidationError(message)
            return transaction_type


class CategoryRuleSerializer(
    OwnedRelationsMixin, serializers.HyperlinkedModelSerializer
):
    class Meta:
        model = CategoryRule
        fields = (
            "url",
            "pattern",
            "match_type",
            "transaction_type",
            "account",
            "amount_min",
            "amount_max",
            "category",
            "tags",
            "priority",
            "is_enabled",
            "source",
            "hits",
            "last_matched_at",
            "created_at",
            "updated_at",
        )
        extra_kwargs = {
            "url": {"view_name": "category-rule-detail"},
            "tags": {"required": False},
            "priority": {
                "required": False,
                "help_text": "Lower first. Defaults to after the last rule.",
            },
        }

    def validate(self, attrs):
        # The model's checks: a blank pattern, the amount limits, a category
        # of another type.
        rule = copy(self.instance) if self.instance else CategoryRule()
        for name, value in attrs.items():
            if name != "tags":
                setattr(rule, name, value)
        try:
            rule.clean()
        except DjangoValidationError as error:
            raise serializers.ValidationError(error.message_dict)
        return attrs


class SuggestRuleSerializer(serializers.Serializer):
    rule = CategoryRuleSerializer(
        allow_null=True, help_text="The first matching rule, or null."
    )


class ApplyRulesSerializer(serializers.Serializer):
    date_from = serializers.DateField(required=False, allow_null=True)
    date_to = serializers.DateField(required=False, allow_null=True)
    replace = serializers.BooleanField(
        default=False,
        help_text="Also change transactions that already have a category.",
    )
    dry_run = serializers.BooleanField(
        default=False, help_text="Only report what would change."
    )


class RuleChangeSerializer(serializers.Serializer):
    transaction = serializers.HyperlinkedRelatedField(
        view_name="transaction-detail", read_only=True
    )
    rule = serializers.HyperlinkedRelatedField(
        view_name="category-rule-detail", read_only=True
    )
    category = serializers.HyperlinkedRelatedField(
        source="rule.category", view_name="category-detail", read_only=True
    )
    new_tags = serializers.HyperlinkedRelatedField(
        many=True, view_name="tag-detail", read_only=True
    )


class AppliedRulesSerializer(serializers.Serializer):
    applied = serializers.BooleanField(help_text="False for a dry run.")
    changes = RuleChangeSerializer(many=True)
