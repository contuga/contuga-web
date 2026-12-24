"""Portfolios the user keeps by hand: bonds, brokers without an API. Their
holdings come from the trades, at the prices the user sets."""

from decimal import Decimal

from django.db import transaction as db_transaction
from django.utils import timezone

from . import positions, services
from .conversion import Converter
from .models import Holding

CENT = Decimal("0.01")


def trade_value(is_buy, quantity, price, fees):
    """The cash a trade moved: a buy costs its fees on top, a sale brings
    in its proceeds less them."""
    gross = quantity * price
    return (gross + fees if is_buy else gross - fees).quantize(CENT)


def held(portfolio, instrument, before, exclude=None):
    """How many units were held just before the given moment."""
    trades = portfolio.trades.filter(instrument=instrument, executed_at__lte=before)
    if exclude is not None:
        trades = trades.exclude(pk=exclude.pk)
    position = positions.replay(trades.select_related("instrument")).get(
        (portfolio.pk, instrument.pk)
    )
    return position.quantity if position else Decimal(0)


@db_transaction.atomic
def save_trade(trade):
    """Saves the trade and books it anew, so its transaction follows any
    change."""
    old = None if trade._state.adding else trade.transaction
    trade.value = trade_value(trade.is_buy, trade.quantity, trade.price, trade.fees)
    trade.currency_code = trade.instrument.currency_code
    trade.transaction = None
    trade.booked = False
    trade.save()
    if old is not None:
        old.delete()
    services.book_trades(trade.portfolio)
    refresh(trade.portfolio)


@db_transaction.atomic
def delete_trade(trade):
    portfolio, booked = trade.portfolio, trade.transaction
    trade.delete()
    if booked is not None:
        booked.delete()
    refresh(portfolio)


@db_transaction.atomic
def save_payment(payment):
    """Saves the payment and books it anew as income, as save_trade does."""
    old = None if payment._state.adding else payment.transaction
    payment.transaction = None
    payment.booked = False
    payment.save()
    if old is not None:
        old.delete()
    services.book_payments(payment.portfolio)
    update_value(payment.portfolio)


@db_transaction.atomic
def delete_payment(payment):
    portfolio, booked = payment.portfolio, payment.transaction
    payment.delete()
    if booked is not None:
        booked.delete()
    update_value(portfolio)


@db_transaction.atomic
def refresh(portfolio):
    """Holdings replayed from the trades, keeping the prices set before (a
    new holding starts at its average price), and the portfolio's value."""
    prices = {
        holding.instrument_id: holding.current_price
        for holding in portfolio.holdings.all()
    }
    replayed = positions.replay(portfolio.trades.select_related("instrument"))
    holdings = []
    for (_portfolio, instrument_pk), position in replayed.items():
        if not position.quantity:
            continue
        average = position.average_price or Decimal(0)
        holdings.append(
            Holding(
                instrument=position.instrument,
                quantity=position.quantity,
                average_price=average,
                current_price=prices.get(instrument_pk, average),
            )
        )
    services.replace_holdings(portfolio, holdings)
    update_value(portfolio)


def update_value(portfolio):
    """Values the holdings and the cash of the linked accounts in the
    portfolio's currency. What has no rate is left out."""
    today = timezone.localdate()
    convert = Converter(portfolio.owner, portfolio.currency, [today])
    holdings = list(portfolio.holdings.select_related("instrument"))
    value = invested = Decimal(0)
    for holding in holdings:
        code = holding.instrument.currency_code
        worth = convert(holding.value, code, today)
        cost = convert(holding.cost, code, today)
        holding.unrealised = None
        if worth is not None and cost is not None:
            value += worth
            invested += cost
            holding.unrealised = (worth - cost).quantize(CENT)
    Holding.objects.bulk_update(holdings, ["unrealised"])

    cash = Decimal(0)
    for account in portfolio.accounts.select_related("currency"):
        code = account.currency.code if account.currency else ""
        converted = convert(account.balance, code, today) if code else None
        cash += converted or 0
    services.save_value(
        portfolio,
        total=(value + cash).quantize(CENT),
        cash=cash.quantize(CENT),
        invested=invested.quantize(CENT),
        unrealised=(value - invested).quantize(CENT),
    )
