import itertools
from datetime import date, datetime, time
from decimal import Decimal

from django.utils import timezone

from .. import constants
from ..models import Holding, Instrument, Payment, Portfolio, Trade

references = itertools.count(1)


def moment(day):
    if isinstance(day, datetime):
        return day
    return timezone.make_aware(datetime.combine(day, time(12)))


class InvestmentsMixin:
    def create_portfolio(
        self, name="Broker", owner=None, accounts=(), provider=constants.TRADING212
    ):
        portfolio = Portfolio.objects.create(
            owner=owner or self.user,
            name=name,
            provider=provider,
            currency=getattr(self, "currency", None),
        )
        for account in accounts:
            account.portfolio = portfolio
            account.save()
        return portfolio

    def create_instrument(
        self, ticker="ACME", name="Acme", currency_code="EUR", sector=None, owner=None
    ):
        return Instrument.objects.get_or_create(
            owner=owner or self.user,
            ticker=ticker,
            defaults={
                "name": name,
                "currency_code": currency_code,
                "sector": sector,
            },
        )[0]

    def create_trade(
        self,
        value="100",
        side=constants.BUY,
        when=date(2025, 9, 2),
        executed_at=None,
        quantity="1",
        price=None,
        currency_code="EUR",
        realised=None,
        fees="0",
        instrument=None,
        portfolio=None,
    ):
        return Trade.objects.create(
            portfolio=portfolio or self.portfolio,
            instrument=instrument or self.create_instrument(),
            reference=f"r{next(references)}",
            side=side,
            quantity=Decimal(quantity),
            price=Decimal(price or Decimal(value) / Decimal(quantity)),
            value=Decimal(value),
            currency_code=currency_code,
            fees=Decimal(fees),
            realised=None if realised is None else Decimal(realised),
            executed_at=executed_at or moment(when),
        )

    def create_payment(
        self,
        amount="10",
        kind=constants.DIVIDEND,
        when=date(2025, 9, 15),
        currency_code="EUR",
        instrument=None,
        withheld_tax=None,
        portfolio=None,
    ):
        return Payment.objects.create(
            portfolio=portfolio or self.portfolio,
            instrument=(
                instrument or self.create_instrument()
                if kind == constants.DIVIDEND
                else instrument
            ),
            reference=f"p{next(references)}",
            kind=kind,
            amount=Decimal(amount),
            currency_code=currency_code,
            withheld_tax=None if withheld_tax is None else Decimal(withheld_tax),
            paid_at=moment(when),
        )

    def create_holding(
        self, quantity="1", average="100", current="120", instrument=None, **kwargs
    ):
        return Holding.objects.create(
            portfolio=kwargs.get("portfolio") or self.portfolio,
            instrument=instrument or self.create_instrument(),
            quantity=Decimal(quantity),
            average_price=Decimal(average),
            current_price=Decimal(current),
            unrealised=kwargs.get("unrealised"),
        )
