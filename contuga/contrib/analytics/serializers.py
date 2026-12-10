from drf_spectacular.utils import extend_schema_serializer
from rest_framework import serializers

from contuga.contrib.budgets import utils as budget_utils

from .constants import REPORT_UNIT_CHOICES
from .utils import recurring


class ReportCurrencySerializer(serializers.Serializer):
    name = serializers.CharField(max_length=254)
    code = serializers.CharField(max_length=3)


class ReportItemSerializer(serializers.Serializer):
    day = serializers.IntegerField(required=False)
    month = serializers.IntegerField()
    year = serializers.IntegerField()
    income = serializers.DecimalField(max_digits=14, decimal_places=2)
    expenditures = serializers.DecimalField(max_digits=14, decimal_places=2)
    balance = serializers.DecimalField(max_digits=14, decimal_places=2, required=False)


class ReportsSerializer(serializers.Serializer):
    pk = serializers.UUIDField()
    name = serializers.CharField()
    currency = ReportCurrencySerializer()
    reports = ReportItemSerializer(many=True)


# The analytics list isn't paginated, but keeps the same envelope as the
# paginated endpoints. many=False stops drf-spectacular wrapping it in an array.
@extend_schema_serializer(many=False)
class ReportsListSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = ReportsSerializer(many=True)


class PeriodSerializer(serializers.Serializer):
    start_date = serializers.DateField()
    end_date = serializers.DateField()


class SummarySerializer(serializers.Serializer):
    income = serializers.DecimalField(max_digits=14, decimal_places=2)
    expenditures = serializers.DecimalField(max_digits=14, decimal_places=2)
    net = serializers.DecimalField(max_digits=14, decimal_places=2)
    savings_rate = serializers.DecimalField(
        max_digits=7,
        decimal_places=1,
        allow_null=True,
        help_text="Net as a percentage of income. Empty without income.",
    )


class CategorySpendingSerializer(serializers.Serializer):
    pk = serializers.UUIDField(allow_null=True, help_text="Empty for uncategorised.")
    name = serializers.CharField(allow_null=True)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2)


class CategoryTrendSerializer(serializers.Serializer):
    pk = serializers.UUIDField(allow_null=True, help_text="Empty for uncategorised.")
    name = serializers.CharField(allow_null=True)
    amounts = serializers.ListField(
        child=serializers.DecimalField(max_digits=14, decimal_places=2),
        help_text="One amount per period.",
    )


class CategoryTrendsSerializer(serializers.Serializer):
    periods = serializers.ListField(
        child=serializers.DateField(),
        help_text="The first day of each month or each day, by report unit.",
    )
    categories = CategoryTrendSerializer(
        many=True, help_text="The five categories with the most spending."
    )
    other = serializers.ListField(
        child=serializers.DecimalField(max_digits=14, decimal_places=2),
        help_text="Spending in all other categories, per period.",
    )


class TagSpendingSerializer(serializers.Serializer):
    pk = serializers.UUIDField()
    name = serializers.CharField()
    amount = serializers.DecimalField(max_digits=14, decimal_places=2)


class ExpenditureSerializer(serializers.Serializer):
    pk = serializers.UUIDField()
    date = serializers.DateField()
    amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    description = serializers.CharField()
    category = serializers.CharField(allow_null=True)
    account = serializers.CharField()


class BudgetCategorySerializer(serializers.Serializer):
    pk = serializers.UUIDField()
    name = serializers.CharField()


class BudgetStatusSerializer(serializers.Serializer):
    pk = serializers.UUIDField()
    category = BudgetCategorySerializer()
    amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    spent = serializers.DecimalField(max_digits=14, decimal_places=2)
    remaining = serializers.DecimalField(
        max_digits=14, decimal_places=2, help_text="Negative when overspent."
    )
    ratio = serializers.DecimalField(
        max_digits=7, decimal_places=1, help_text="Spent as a percentage of amount."
    )
    status = serializers.ChoiceField(
        choices=[budget_utils.ON_TRACK, budget_utils.NEARLY_SPENT, budget_utils.OVER]
    )


class CurrencyOverviewSerializer(SummarySerializer):
    currency = ReportCurrencySerializer()
    previous = SummarySerializer()
    categories = CategorySpendingSerializer(many=True)
    category_trends = CategoryTrendsSerializer()
    tags = TagSpendingSerializer(
        many=True,
        help_text="A transaction with several tags counts towards each of them.",
    )
    largest_expenditures = ExpenditureSerializer(many=True)
    budgets = BudgetStatusSerializer(
        many=True, help_text="Spending against each budget in budget_month."
    )


class NetWorthPointSerializer(serializers.Serializer):
    period = serializers.DateField(help_text="The first day of the month or the day.")
    amount = serializers.DecimalField(max_digits=16, decimal_places=2)


class ConvertedOverviewSerializer(SummarySerializer):
    currency = ReportCurrencySerializer(help_text="The base currency.")
    previous = SummarySerializer()
    net_worth = serializers.DecimalField(
        max_digits=16,
        decimal_places=2,
        help_text="The balances of all active accounts at the end date.",
    )
    net_worth_history = NetWorthPointSerializer(
        many=True,
        help_text="Net worth at the end of each period, converted with the rates "
        "at that time. Before a currency's first rate, its earliest is used.",
    )
    missing_rates = ReportCurrencySerializer(
        many=True,
        help_text="Currencies without an exchange rate, left out of the totals.",
    )


class OverviewSerializer(serializers.Serializer):
    report_unit = serializers.ChoiceField(choices=REPORT_UNIT_CHOICES)
    budget_month = serializers.DateField(
        help_text="The month of end_date. Budgets count from its 1st to end_date."
    )
    period = PeriodSerializer()
    previous_period = PeriodSerializer()
    currencies = CurrencyOverviewSerializer(many=True)
    converted = ConvertedOverviewSerializer(
        allow_null=True,
        help_text="Totals in the base currency, using the exchange rates on the "
        "end date for both periods, or a currency's earliest rate before its "
        "first one. Empty without a base currency, or when everything is in it.",
    )


class RecurringPaymentSerializer(serializers.Serializer):
    description = serializers.CharField(help_text="The latest payment's description.")
    category = serializers.CharField(
        allow_null=True, help_text="The most common category."
    )
    currency = ReportCurrencySerializer()
    frequency = serializers.ChoiceField(
        choices=[
            recurring.WEEKLY,
            recurring.MONTHLY,
            recurring.QUARTERLY,
            recurring.YEARLY,
        ]
    )
    amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, help_text="The median payment."
    )
    monthly_amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    occurrences = serializers.IntegerField()
    last_date = serializers.DateField()
    next_date = serializers.DateField(help_text="One period after the last payment.")
    last_transaction = serializers.UUIDField()


class RecurringTotalSerializer(serializers.Serializer):
    currency = ReportCurrencySerializer()
    monthly_amount = serializers.DecimalField(max_digits=14, decimal_places=2)


class RecurringPaymentsSerializer(serializers.Serializer):
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    payments = RecurringPaymentSerializer(many=True)
    totals = RecurringTotalSerializer(many=True)
