"""What every provider does with what it fetched: instruments, trades booked
as transactions in the investment accounts, holdings and daily snapshots."""

import hashlib

from django.db import transaction as db_transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from contuga.contrib.accounts.signals import recalculate_balances
from contuga.contrib.currencies.models import Currency
from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.contrib.transactions.models import Transaction

from .models import Holding, Instrument, Snapshot, Trade


def find_currency(user, code):
    """The user's currency with this ISO code, created if they have none."""
    currency = Currency.objects.filter(author=user, code__iexact=code).first()
    return currency or Currency.objects.create(author=user, name=code, code=code)


def instruments(user, found):
    """The user's instruments for the given {ticker: (name, isin, currency)},
    created when new, by ticker. Names and ISINs follow the broker."""
    known = {
        instrument.ticker: instrument
        for instrument in Instrument.objects.filter(owner=user, ticker__in=found)
    }
    for ticker, (name, isin, currency_code) in found.items():
        instrument = known.get(ticker)
        if instrument is None:
            known[ticker] = Instrument.objects.create(
                owner=user,
                ticker=ticker,
                name=name or ticker,
                isin=isin or "",
                currency_code=currency_code,
            )
        elif (name and instrument.name != name) or (isin and instrument.isin != isin):
            instrument.name = name or instrument.name
            instrument.isin = isin or instrument.isin
            instrument.save(update_fields=["name", "isin", "updated_at"])
    return known


def describe(trade):
    if trade.is_buy:
        return _("Bought: %(name)s") % {"name": trade.instrument.name}
    return _("Sold: %(name)s") % {"name": trade.instrument.name}


def describe_payment(payment):
    if payment.instrument is None:
        return _("Interest: %(name)s") % {"name": payment.portfolio.name}
    return _("Dividend: %(name)s") % {"name": payment.instrument.name}


def fingerprint(record):
    kind = "trade" if isinstance(record, Trade) else "payment"
    key = "\x1f".join(
        [kind, record.portfolio.provider, record.reference or str(record.pk)]
    )
    return hashlib.sha256(key.encode()).hexdigest()


@db_transaction.atomic
def book_trades(portfolio):
    """Each trade not booked yet becomes a transaction in the portfolio's
    account in its currency: a buy is money out, a sale money in. Trades in
    a currency without an account wait for one. Returns how many were
    booked."""
    return book(
        portfolio,
        portfolio.trades.order_by("executed_at"),
        lambda trade: (
            EXPENDITURE if trade.is_buy else INCOME,
            trade.value,
            describe(trade),
            trade.executed_at,
        ),
    )


@db_transaction.atomic
def book_payments(portfolio):
    """Dividends and interest become income, as trades do. Only for brokers
    that don't report them with the rest of the cash history."""
    return book(
        portfolio,
        portfolio.payments.order_by("paid_at"),
        lambda payment: (
            INCOME,
            payment.amount,
            describe_payment(payment),
            payment.paid_at,
        ),
    )


def book(portfolio, records, entry):
    accounts = {
        account.currency.code.upper(): account
        for account in portfolio.accounts.select_related("currency")
        if account.currency and account.currency.code
    }
    records = [
        record
        for record in records.filter(booked=False).select_related(
            "instrument", "portfolio"
        )
        if record.currency_code.upper() in accounts
    ]
    if not records:
        return 0

    fingerprints = {record.pk: fingerprint(record) for record in records}
    # Booked before, such as by a connection that was later removed.
    existing = {
        transaction.import_fingerprint: transaction
        for transaction in Transaction.objects.filter(
            account__in=accounts.values(),
            import_fingerprint__in=fingerprints.values(),
        )
    }
    new = []
    for record in records:
        transaction = existing.get(fingerprints[record.pk])
        if transaction is None:
            kind, amount, description, moment = entry(record)
            transaction = Transaction(
                author=portfolio.owner,
                account=accounts[record.currency_code.upper()],
                type=kind,
                amount=amount,
                description=description,
                date=timezone.localdate(moment),
                import_fingerprint=fingerprints[record.pk],
            )
            new.append(transaction)
        record.transaction = transaction
        record.booked = True
    # In bulk: the balance signal would run once per transaction.
    Transaction.objects.bulk_create(new)
    type(records[0]).objects.bulk_update(
        records, ["transaction", "booked", "updated_at"]
    )
    recalculate_balances(portfolio.owner)
    return len(records)


@db_transaction.atomic
def replace_holdings(portfolio, holdings):
    """holdings: Holding objects, without a portfolio, for everything held
    now."""
    portfolio.holdings.all().delete()
    for holding in holdings:
        holding.portfolio = portfolio
    Holding.objects.bulk_create(holdings)


def save_value(portfolio, total, cash, invested, unrealised):
    """The portfolio's value now, kept as today's snapshot too."""
    portfolio.total = total
    portfolio.cash = cash
    portfolio.invested = invested
    portfolio.unrealised = unrealised
    portfolio.synced_at = timezone.now()
    portfolio.save()
    Snapshot.objects.update_or_create(
        portfolio=portfolio,
        date=timezone.localdate(),
        defaults={
            "total": total,
            "cash": cash,
            "invested": invested,
            "unrealised": unrealised,
        },
    )
