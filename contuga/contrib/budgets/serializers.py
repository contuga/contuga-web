from rest_framework import serializers

from contuga.contrib.currencies.models import Currency

from . import utils
from .forms import budget_categories
from .models import Budget


class BudgetSerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = Budget
        fields = "__all__"
        extra_kwargs = {"author": {"read_only": True}}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        request = self.context.get("request")

        if request and request.user.is_authenticated:
            self.fields["category"].queryset = budget_categories(request.user)
            self.fields["currency"].queryset = Currency.objects.filter(
                author=request.user
            )


class BudgetMonthSerializer(serializers.Serializer):
    month = serializers.DateField(help_text="The first day of the month.")
    spent = serializers.DecimalField(max_digits=14, decimal_places=2)
    ratio = serializers.DecimalField(
        max_digits=7, decimal_places=1, help_text="Spent as a percentage of amount."
    )
    status = serializers.ChoiceField(
        choices=[utils.ON_TRACK, utils.NEARLY_SPENT, utils.OVER]
    )


class BudgetHistorySerializer(serializers.Serializer):
    months = BudgetMonthSerializer(
        many=True,
        help_text="Oldest first. The last one is the current month, still running. "
        "Every month is measured against today's amount.",
    )
    kept = serializers.IntegerField(help_text="Finished months that weren't over.")
    finished = serializers.IntegerField()
