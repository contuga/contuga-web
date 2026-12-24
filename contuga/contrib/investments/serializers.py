from rest_framework import serializers

from .models import Holding, Instrument, Payment, Portfolio, Trade


def money(**kwargs):
    return serializers.DecimalField(max_digits=18, decimal_places=2, **kwargs)


def precise(**kwargs):
    return serializers.DecimalField(max_digits=28, decimal_places=10, **kwargs)


class HoldingSerializer(serializers.HyperlinkedModelSerializer):
    cost = precise(read_only=True, help_text="Quantity × average price.")
    value = precise(read_only=True, help_text="Quantity × current price.")

    class Meta:
        model = Holding
        fields = (
            "instrument",
            "quantity",
            "average_price",
            "current_price",
            "cost",
            "value",
            "unrealised",
        )
        extra_kwargs = {"instrument": {"view_name": "instrument-detail"}}


class PortfolioSerializer(serializers.HyperlinkedModelSerializer):
    holdings = HoldingSerializer(many=True, read_only=True)

    class Meta:
        model = Portfolio
        fields = (
            "url",
            "name",
            "provider",
            "currency",
            "total",
            "cash",
            "invested",
            "unrealised",
            "synced_at",
            "accounts",
            "holdings",
        )
        extra_kwargs = {"url": {"view_name": "portfolio-detail"}}


class InstrumentSerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = Instrument
        fields = ("url", "ticker", "name", "isin", "currency_code", "sector", "tags")
        extra_kwargs = {"url": {"view_name": "instrument-detail"}}


class TradeSerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = Trade
        fields = (
            "url",
            "portfolio",
            "instrument",
            "side",
            "quantity",
            "price",
            "value",
            "currency_code",
            "fees",
            "realised",
            "executed_at",
            "transaction",
        )
        extra_kwargs = {
            "url": {"view_name": "trade-detail"},
            "portfolio": {"view_name": "portfolio-detail"},
            "instrument": {"view_name": "instrument-detail"},
        }


class PaymentSerializer(serializers.HyperlinkedModelSerializer):
    class Meta:
        model = Payment
        fields = (
            "url",
            "portfolio",
            "instrument",
            "kind",
            "amount",
            "currency_code",
            "withheld_tax",
            "paid_at",
        )
        extra_kwargs = {
            "url": {"view_name": "payment-detail"},
            "portfolio": {"view_name": "portfolio-detail"},
            "instrument": {"view_name": "instrument-detail"},
        }


# Reports ---------------------------------------------------------------


class ReportSerializer(serializers.Serializer):
    currency = serializers.CharField(
        source="currency_code",
        help_text="What amounts are converted to: the base currency, else the "
        "first portfolio's. Empty when neither is set.",
    )
    missing_rates = serializers.ListField(
        child=serializers.CharField(),
        help_text="Currencies left out of the amounts for want of a rate.",
    )


class ActivitySerializer(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField())
    bought = serializers.ListField(child=money())
    sold = serializers.ListField(child=money())
    buys = serializers.ListField(child=serializers.IntegerField())
    sells = serializers.ListField(child=serializers.IntegerField())


class SingleInstrumentSerializer(serializers.Serializer):
    instrument = serializers.HyperlinkedRelatedField(
        view_name="instrument-detail", read_only=True
    )
    bought_units = precise()
    sold_units = precise()
    average_buy_price = precise(allow_null=True)
    average_sell_price = precise(allow_null=True)


class TradeSummarySerializer(serializers.Serializer):
    bought = money()
    sold = money()
    profit = money()
    loss = money()
    result = money()
    fees = money()
    buys = serializers.IntegerField()
    sells = serializers.IntegerField()
    instruments = serializers.IntegerField()
    unknown_results = serializers.IntegerField(
        help_text="Sales whose result can't be worked out."
    )
    tax_due = money(
        allow_null=True, help_text="Empty without a tax rate in the settings."
    )
    single = SingleInstrumentSerializer(
        allow_null=True, help_text="Only when the trades are in one instrument."
    )


class TradesReportSerializer(ReportSerializer):
    activity = ActivitySerializer()
    summary = TradeSummarySerializer()


class SeriesSerializer(serializers.Serializer):
    label = serializers.CharField()
    data = serializers.ListField(child=money())


class IncomeSerializer(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField())
    dividends = serializers.ListField(child=money())
    interest = serializers.ListField(child=money())
    by_instrument = SeriesSerializer(many=True)


class PaymentSummarySerializer(serializers.Serializer):
    dividends = money()
    interest = money()
    withheld = money()
    gross = money()
    untaxed = money(help_text="Dividends with no tax withheld.")
    count = serializers.IntegerField()
    instruments = serializers.IntegerField()
    average = money(allow_null=True)
    per_instrument = money(allow_null=True)
    payments_per_instrument = money(allow_null=True)
    withheld_rate = money(allow_null=True)
    tax_due = money(allow_null=True)


class IncomeReportSerializer(ReportSerializer):
    income = IncomeSerializer()
    summary = PaymentSummarySerializer()


class ShareSerializer(serializers.Serializer):
    label = serializers.CharField()
    value = money()


class AllocationReportSerializer(ReportSerializer):
    by_instrument = ShareSerializer(many=True)
    by_sector = ShareSerializer(many=True)
    cost_by_instrument = ShareSerializer(many=True)
    instruments_by_sector = ShareSerializer(many=True)
    bought_by_instrument = ShareSerializer(many=True)
    bought_by_sector = ShareSerializer(many=True)
    received_by_instrument = ShareSerializer(many=True)
    dividends_by_sector = ShareSerializer(many=True)


class SaleSerializer(serializers.Serializer):
    trade = serializers.HyperlinkedRelatedField(
        view_name="trade-detail", read_only=True
    )
    date = serializers.DateField()
    instrument = serializers.HyperlinkedRelatedField(
        view_name="instrument-detail", read_only=True
    )
    quantity = precise()
    currency = serializers.CharField()
    proceeds = money()
    cost = money(allow_null=True)
    result = money(allow_null=True)
    rate = precise(allow_null=True)
    converted_proceeds = money(allow_null=True)
    converted_cost = money(allow_null=True)
    converted_result = money(allow_null=True)


class SalesTotalsSerializer(serializers.Serializer):
    proceeds = money()
    cost = money()
    profit = money()
    loss = money()
    result = money()
    unknown = serializers.IntegerField()
    tax_due = money(allow_null=True)


class SalesReportSerializer(ReportSerializer):
    rows = SaleSerializer(many=True)
    totals = SalesTotalsSerializer()


class PaymentRowSerializer(serializers.Serializer):
    payment = serializers.HyperlinkedRelatedField(
        view_name="payment-detail", read_only=True
    )
    date = serializers.DateField()
    instrument = serializers.HyperlinkedRelatedField(
        view_name="instrument-detail", read_only=True, allow_null=True
    )
    kind = serializers.CharField()
    currency = serializers.CharField()
    amount = money()
    withheld = money(allow_null=True)
    gross = money()
    rate = precise(allow_null=True)
    converted_amount = money(allow_null=True)
    converted_withheld = money(allow_null=True)
    converted_gross = money(allow_null=True)
    tax_due = money(allow_null=True)


class PaymentTotalsSerializer(serializers.Serializer):
    amount = money()
    withheld = money()
    gross = money()
    tax_due = money(allow_null=True)
    unknown = serializers.IntegerField()


class PaymentsReportSerializer(ReportSerializer):
    rows = PaymentRowSerializer(many=True)
    totals = PaymentTotalsSerializer()
