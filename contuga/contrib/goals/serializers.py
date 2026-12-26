from rest_framework import serializers

from contuga.serializers import OwnedRelationsMixin

from .models import STATUSES, Goal


class GoalSerializer(OwnedRelationsMixin, serializers.HyperlinkedModelSerializer):
    saved = serializers.DecimalField(max_digits=22, decimal_places=2, read_only=True)
    remaining = serializers.DecimalField(
        max_digits=22, decimal_places=2, read_only=True
    )
    monthly = serializers.DecimalField(
        max_digits=22,
        decimal_places=2,
        read_only=True,
        allow_null=True,
        help_text="What to put aside each month to reach the goal by its date.",
    )
    status = serializers.ChoiceField(choices=STATUSES, read_only=True)

    class Meta:
        model = Goal
        fields = "__all__"
        extra_kwargs = {"author": {"read_only": True}}
