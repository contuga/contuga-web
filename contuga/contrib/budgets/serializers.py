from rest_framework import serializers

from contuga.contrib.currencies.models import Currency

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
