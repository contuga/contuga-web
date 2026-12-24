"""Syncing an eToro account a request at a time, because of the API's rate
limits. eToro reports positions rather than orders, all in USD: opening one
is a buy, closing it a sale."""

from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from contuga.contrib.investments import constants as investment_constants
from contuga.contrib.investments import services as investments
from contuga.contrib.investments.models import (
    Holding,
    Payment,
    Portfolio,
    Snapshot,
    Trade,
)

from .client import Client, Forbidden, unexpected_answer
from .models import Connection

CURRENCY = "USD"
POSITIONS = "positions"
HISTORY = "history"
BALANCES = "balances"
# eToro opened in 2007, so the first sync reads everything from then on.
EARLIEST = "2007-01-01"
# A new sync reads again what closed this long before the last known close.
OVERLAP = timedelta(days=7)
# The value history eToro keeps.
BALANCE_DAYS = 364
CENT = Decimal("0.01")
PRECISE = Decimal("1e-10")


def connect(user, api_key, user_key):
    """Saves the keys after checking that they work. EtoroError when they
    don't."""
    external_id = Client(api_key, user_key).account()
    connection = Connection.objects.filter(user=user).first() or Connection(user=user)
    if connection.external_id and connection.external_id != external_id:
        raise ValidationError(
            _(
                "These keys are for another eToro account. Disconnect the "
                "current one first."
            )
        )
    connection.external_id = external_id
    connection.set_keys(api_key, user_key)
    with db_transaction.atomic():
        if connection.portfolio_id is None:
            connection.portfolio = Portfolio.objects.create(
                owner=user,
                name="eToro",
                provider=investment_constants.ETORO,
                currency=investments.find_currency(user, CURRENCY),
            )
        connection.save()
    return connection


def disconnect(connection):
    """Forgets the keys, the trades and the portfolio. Booked transactions
    stay, and the account becomes an ordinary one."""
    connection.portfolio.delete()


# Fetching ------------------------------------------------------------------


def start(connection):
    """Queues a pass. What an interrupted sync left goes first: the history
    it was reading is older than what a new pass reads."""
    full_pass = [
        [POSITIONS, ""],
        [HISTORY, f"{history_start(connection)}|1"],
        [BALANCES, ""],
    ]
    kinds = {POSITIONS, BALANCES}
    left = [
        step
        for step in connection.queue
        if step[0] not in kinds and step not in full_pass
    ]
    connection.queue = left + full_pass
    connection.save(update_fields=["queue", "updated_at"])


def history_start(connection):
    if connection.last_synced_at is None:
        return EARLIEST
    last = (
        connection.portfolio.trades.filter(side=investment_constants.SELL)
        .order_by("-executed_at")
        .first()
    )
    if last is None:
        return EARLIEST
    return timezone.localdate(last.executed_at - OVERLAP).isoformat()


def step(connection):
    """Makes the next request. Returns how many seconds to wait before
    another one."""
    if not connection.queue:
        return 0
    current = connection.queue[0]
    kind, argument = current
    client = connection.client()
    if kind == POSITIONS:
        data, wait = client.portfolio()
        found = read_portfolio(connection, client, data)
    elif kind == HISTORY:
        min_date, page = argument.split("|")
        items, wait = client.history(min_date, int(page))
        found = read_history(connection, client, items)
    else:
        today = timezone.localdate()
        try:
            snapshots, wait = client.balances(
                (today - timedelta(days=BALANCE_DAYS)).isoformat(),
                (today - timedelta(days=1)).isoformat(),
            )
        except Forbidden:
            # A key without access to balances: the history starts today.
            snapshots, wait = [], 0
        found = read_snapshots(snapshots)

    tickers = connection.tickers
    with db_transaction.atomic():
        connection = Connection.objects.select_for_update().get(pk=connection.pk)
        if connection.queue[:1] != [current]:
            # Another tab made the same request.
            return 0
        connection.queue = connection.queue[1:]
        connection.tickers = {**connection.tickers, **tickers}
        if kind == POSITIONS:
            save_portfolio(connection, found)
        elif kind == HISTORY:
            save_new(connection, found)
            if items:
                connection.queue.insert(0, [kind, f"{min_date}|{int(page) + 1}"])
        else:
            save_snapshots(connection, found)
        if not connection.queue:
            connection.last_synced_at = timezone.now()
        connection.save()
    return wait


def instruments(connection, client, ids):
    """{eToro instrument id: the user's instrument}. Names are asked for
    only once, the first time an instrument is seen."""
    ids = set(ids)
    new = [pk for pk in ids if str(pk) not in connection.tickers]
    described = client.instruments(sorted(new)) if new else {}
    for pk in new:
        # eToro may not know an instrument it no longer offers.
        symbol, _name = described.get(pk) or (f"eToro {pk}", None)
        connection.tickers[str(pk)] = symbol[:100]
    tickers = {pk: connection.tickers[str(pk)] for pk in ids}
    known = {
        instrument.ticker: instrument
        for instrument in connection.user.instruments.filter(
            ticker__in=tickers.values()
        )
    }
    missing = {
        ticker: (((described.get(pk) or (None, None))[1] or "")[:254], "", CURRENCY)
        for pk, ticker in tickers.items()
        if ticker not in known
    }
    if missing:
        known.update(investments.instruments(connection.user, missing))
    return {pk: known[ticker] for pk, ticker in tickers.items()}


def read_portfolio(connection, client, data):
    try:
        positions = list(data.get("positions") or [])
        mirrors = list(data.get("mirrors") or [])
        for mirror in mirrors:
            positions += mirror.get("positions") or []
        found = instruments(
            connection, client, [field(item, "instrumentID") for item in positions]
        )
        trades, holdings = [], {}
        for item in positions:
            instrument = found[field(item, "instrumentID")]
            amount = number(item, "amount")
            units = number(item, "units")
            pnl = number(item.get("unrealizedPnL") or item, "pnL")
            # What is still open: a partial close leaves the rest under the
            # same id, and the closed part shows up in the history.
            trades.append(
                opening(
                    connection,
                    instrument,
                    f"open-{field(item, 'positionID')}",
                    units,
                    number(item, "unitsBaseValueDollars", default=amount),
                    read_time(item["openDateTime"]),
                )
            )
            held = holdings.setdefault(
                instrument.pk, [instrument, Decimal(0), Decimal(0), Decimal(0)]
            )
            held[1] += units
            held[2] += amount
            held[3] += pnl
        invested = sum((number(item, "amount") for item in positions), Decimal(0))
        cash = number(data, "credit") + sum(
            (number(mirror, "availableAmount") for mirror in mirrors), Decimal(0)
        )
        unrealised = number(data, "unrealizedPnL")
    except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation) as error:
        raise unexpected_answer() from error
    return {
        "trades": trades,
        "holdings": [
            Holding(
                instrument=instrument,
                quantity=units,
                # In USD, whatever the instrument's currency: what was put in
                # and what it's worth now, leverage included.
                average_price=(amount / units).quantize(PRECISE),
                current_price=((amount + pnl) / units).quantize(PRECISE),
                unrealised=pnl.quantize(CENT),
            )
            for instrument, units, amount, pnl in holdings.values()
            if units
        ],
        "value": {
            "total": cash + invested + unrealised,
            "cash": cash,
            "invested": invested,
            "unrealised": unrealised,
        },
    }


def save_portfolio(connection, found):
    save_new(connection, {"trades": found["trades"], "payments": []})
    follow_open(connection, found["trades"])
    investments.replace_holdings(connection.portfolio, found["holdings"])
    investments.save_value(
        connection.portfolio,
        **{name: value.quantize(CENT) for name, value in found["value"].items()},
    )


def read_history(connection, client, items):
    """Each closed position, or closed part of one: its opening, unless
    it's the open position already bought, its close, and the dividends it
    was paid."""
    try:
        found = instruments(
            connection, client, [field(item, "instrumentID") for item in items]
        )
        bought = {
            trade.reference: trade
            for trade in connection.portfolio.trades.filter(
                reference__in=[f"open-{field(item, 'positionID')}" for item in items]
            )
        }
        trades, payments = [], []
        for item in items:
            instrument = found[field(item, "instrumentID")]
            position = field(item, "positionID")
            units = number(item, "units")
            investment = number(item, "investment")
            initial = number(item, "initialInvestment", default=investment)
            profit = number(item, "netProfit")
            # Overnight fees were charged and dividends paid while it was
            # open; eToro sums them up, dividends negative.
            fees = number(item, "fees", default=Decimal(0))
            overnight = max(fees, Decimal(0))
            closed_at = read_time(item["closeTimestamp"])
            moment = round(closed_at.timestamp() * 1000)
            open_trade = bought.get(f"open-{position}")
            if open_trade is None or open_trade.quantity != units.quantize(PRECISE):
                whole = open_trade is None and investment == initial
                trades.append(
                    opening(
                        connection,
                        instrument,
                        # A part closed early is a buy of its own.
                        f"open-{position}" if whole else f"open-{position}-{moment}",
                        units,
                        investment,
                        read_time(item["openTimestamp"]),
                    )
                )
            value = (investment + profit - overnight).quantize(CENT)
            trades.append(
                Trade(
                    portfolio=connection.portfolio,
                    instrument=instrument,
                    reference=f"close-{position}-{moment}",
                    side=investment_constants.SELL,
                    quantity=units,
                    price=(value / units).quantize(PRECISE),
                    value=value,
                    currency_code=CURRENCY,
                    fees=overnight.quantize(CENT),
                    realised=(profit - overnight).quantize(CENT),
                    executed_at=closed_at,
                )
            )
            if fees < 0:
                payments.append(
                    Payment(
                        portfolio=connection.portfolio,
                        instrument=instrument,
                        reference=f"dividends-{position}-{moment}",
                        kind=investment_constants.DIVIDEND,
                        amount=(-fees).quantize(CENT),
                        currency_code=CURRENCY,
                        paid_at=closed_at,
                    )
                )
    except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation) as error:
        raise unexpected_answer() from error
    return {"trades": trades, "payments": payments}


def opening(connection, instrument, reference, units, value, opened_at):
    value = value.quantize(CENT)
    return Trade(
        portfolio=connection.portfolio,
        instrument=instrument,
        reference=reference,
        side=investment_constants.BUY,
        quantity=units.quantize(PRECISE),
        price=(value / units).quantize(PRECISE),
        value=value,
        currency_code=CURRENCY,
        executed_at=opened_at,
    )


def save_new(connection, found):
    """Trades and payments not known yet; a position is never booked
    twice."""
    portfolio = connection.portfolio
    for model, records in ((Trade, found["trades"]), (Payment, found["payments"])):
        by_reference = {record.reference: record for record in records}
        known = set(
            model.objects.filter(
                portfolio=portfolio, reference__in=by_reference
            ).values_list("reference", flat=True)
        )
        model.objects.bulk_create(
            record
            for reference, record in by_reference.items()
            if reference not in known
        )


def follow_open(connection, trades):
    """After a partial close, an open position's buy shrinks to what is
    still open, and so does its transaction."""
    current = {trade.reference: trade for trade in trades}
    for trade in connection.portfolio.trades.filter(
        reference__in=current
    ).select_related("transaction"):
        new = current[trade.reference]
        if (trade.quantity, trade.value) == (new.quantity, new.value):
            continue
        trade.quantity, trade.value, trade.price = new.quantity, new.value, new.price
        trade.save(update_fields=["quantity", "value", "price", "updated_at"])
        if trade.transaction is not None:
            trade.transaction.amount = trade.value
            trade.transaction.save(update_fields=["amount", "updated_at"])


def read_snapshots(snapshots):
    try:
        return [
            Snapshot(
                date=datetime.strptime(item["date"], "%Y-%m-%d").date(),
                total=number(item, "totalBalance").quantize(CENT),
                cash=number(item, "totalCash").quantize(CENT),
                invested=number(item, "totalInvestedAmount").quantize(CENT),
                unrealised=number(item, "totalPnl").quantize(CENT),
            )
            for item in snapshots
        ]
    except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation) as error:
        raise unexpected_answer() from error


def save_snapshots(connection, snapshots):
    for snapshot in snapshots:
        snapshot.portfolio = connection.portfolio
    # eToro's end of day wins over the value a sync saw during the day.
    Snapshot.objects.bulk_create(
        snapshots,
        update_conflicts=True,
        unique_fields=["portfolio", "date"],
        update_fields=["total", "cash", "invested", "unrealised"],
    )


def field(item, name):
    """eToro spells ids both ways: positionID and positionId."""
    if name in item:
        return item[name]
    return item[name[:-1] + "d"]


def number(item, name, default=None):
    value = item.get(name)
    if value is None:
        if default is None:
            raise KeyError(name)
        return default
    return Decimal(str(value))


def read_time(text):
    moment = datetime.fromisoformat(text)
    if timezone.is_naive(moment):
        moment = timezone.make_aware(moment, timezone.get_fixed_timezone(0))
    return moment


# Booking -------------------------------------------------------------------


@db_transaction.atomic
def link_account(connection, account):
    """The account that receives the trades and dividends, or None."""
    portfolio = connection.portfolio
    portfolio.accounts.exclude(pk=getattr(account, "pk", None)).update(portfolio=None)
    if account is not None:
        account.portfolio = portfolio
        account.save(update_fields=["portfolio", "updated_at"])


def finish(connection):
    investments.book_trades(connection.portfolio)
    investments.book_payments(connection.portfolio)
