"""Syncing a Trading 212 account: its history is fetched a page at a time,
because of the API's rate limits, then offered as draft imports."""

import hashlib
from collections import Counter, defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.translation import gettext as _

from contuga.contrib.accounts.models import Account
from contuga.contrib.imports import parsing
from contuga.contrib.imports import services as import_services
from contuga.contrib.imports.models import ImportBatch
from contuga.contrib.investments import constants as investment_constants
from contuga.contrib.investments import services as investments
from contuga.contrib.investments.models import Holding, Payment, Portfolio, Trade
from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.contrib.transactions.models import Transaction

from .client import Client, unexpected_answer
from .models import Connection, Entry, LinkedAccount

CASH = "cash"
PORTFOLIO = "portfolio"
TRANSACTIONS = "transactions"
DIVIDENDS = "dividends"
ORDERS = "orders"
# Orders first: they name the instruments the portfolio holds.
FULL_PASS = [
    [ORDERS, ""],
    [PORTFOLIO, ""],
    [CASH, ""],
    [TRANSACTIONS, ""],
    [DIVIDENDS, ""],
]

# Only these can be the other half of a transfer between accounts.
TRANSFER_TYPES = ("DEPOSIT", "WITHDRAW", "TRANSFER")
CENT = Decimal("0.01")


def connect(user, key_id, secret):
    """Saves the keys after checking that they work. Trading212Error when
    they don't."""
    external_id, currency_code = Client(key_id, secret).account()
    connection = Connection.objects.filter(user=user).first() or Connection(user=user)
    if connection.external_id and connection.external_id != external_id:
        raise ValidationError(
            _(
                "This key is for another Trading 212 account. Disconnect the "
                "current one first."
            )
        )
    connection.external_id = external_id
    connection.currency_code = currency_code
    connection.set_keys(key_id, secret)
    with db_transaction.atomic():
        if connection.portfolio_id is None:
            connection.portfolio = Portfolio.objects.create(
                owner=user,
                name="Trading 212",
                provider=investment_constants.TRADING212,
                currency=investments.find_currency(user, currency_code),
            )
        connection.save()
    return connection


@db_transaction.atomic
def disconnect(connection):
    """Forgets the keys, the fetched history and the portfolio. Imported
    and booked transactions stay, and their accounts become ordinary ones."""
    drafts(connection).delete()
    connection.portfolio.delete()


def drafts(connection):
    return ImportBatch.objects.filter(
        status=ImportBatch.DRAFT,
        pk__in=connection.entries.exclude(batch=None).values("batch"),
    )


# Fetching ------------------------------------------------------------------


def start(connection):
    """Queues a pass from the newest entries. What an interrupted sync left
    goes first: it fills the gap below the entries already fetched, which a
    new pass would stop at."""
    connection.queue = [
        step for step in connection.queue if step not in FULL_PASS
    ] + FULL_PASS
    connection.save(update_fields=["queue", "updated_at"])


def step(connection):
    """Makes the next request. Returns how many seconds to wait before
    another one."""
    if not connection.queue:
        return 0
    current = connection.queue[0]
    kind, query = current
    client = connection.client()
    if kind == CASH:
        cash, page = client.cash(), None
    elif kind == PORTFOLIO:
        page = client.portfolio()
        holdings = read_holdings(connection, page.items)
    elif kind == ORDERS:
        page = client.history(kind, query)
        trades = read_trades(connection, page.items)
    else:
        page = client.history(kind, query)
        entries = [read_entry(connection, kind, item) for item in page.items]

    with db_transaction.atomic():
        connection = Connection.objects.select_for_update().get(pk=connection.pk)
        if connection.queue[:1] != [current]:
            # Another tab made the same request.
            return 0
        connection.queue = connection.queue[1:]
        if page is None:
            investments.save_value(
                connection.portfolio,
                total=cash["total"],
                cash=cash["free"],
                invested=cash["invested"],
                unrealised=cash["ppl"],
            )
        elif kind == PORTFOLIO:
            investments.replace_holdings(connection.portfolio, holdings)
        elif kind == ORDERS:
            # A page of cancelled orders only says nothing about what's known.
            if (save_trades(connection, trades) or not trades) and page.next_query:
                connection.queue.insert(0, [kind, page.next_query])
        elif save_new(connection, kind, entries) and page.next_query:
            connection.queue.insert(0, [kind, page.next_query])
        if not connection.queue:
            connection.last_synced_at = timezone.now()
        connection.save()
    return page.wait if page else 0


def save_new(connection, kind, entries):
    known = set(
        connection.entries.filter(
            kind=kind, reference__in=[entry.reference for entry in entries]
        ).values_list("reference", flat=True)
    )
    new = {entry.reference: entry for entry in entries if entry.reference not in known}
    Entry.objects.bulk_create(new.values())
    return len(new)


def save_trades(connection, trades):
    known = set(
        connection.portfolio.trades.filter(
            reference__in=[trade.reference for trade in trades]
        ).values_list("reference", flat=True)
    )
    new = [trade for trade in trades if trade.reference not in known]
    Trade.objects.bulk_create(new)
    return len(new)


def read_trades(connection, items):
    """The trades among a page of orders: one for each fill. Cancelled
    orders have none."""
    try:
        filled = [
            item
            for item in items
            if item.get("fill") and item["fill"].get("type") == "TRADE"
        ]
        # Newest first, so the newest name is the one kept.
        found = instruments(
            connection,
            [item["order"]["instrument"] for item in reversed(filled)],
        )
        return [read_trade(connection, item, found) for item in filled]
    except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation) as error:
        raise unexpected_answer() from error


def read_trade(connection, item, found):
    order, fill = item["order"], item["fill"]
    wallet = fill["walletImpact"]
    realised = wallet.get("realisedProfitLoss")
    return Trade(
        portfolio=connection.portfolio,
        instrument=found[order["instrument"]["ticker"]],
        reference=str(fill["id"]),
        side=(
            investment_constants.BUY
            if order["side"] == "BUY"
            else investment_constants.SELL
        ),
        quantity=abs(Decimal(str(fill["quantity"]))),
        price=Decimal(str(fill["price"])),
        # Conversion fees are included; they're listed in "taxes".
        value=abs(Decimal(str(wallet["netValue"]))),
        currency_code=wallet["currency"],
        fees=-sum(
            (Decimal(str(tax["quantity"])) for tax in wallet.get("taxes") or []),
            Decimal(0),
        ),
        realised=None if realised is None else Decimal(str(realised)),
        executed_at=read_time(fill["filledAt"]),
    )


def instruments(connection, described):
    """The user's instruments for these API instrument objects."""
    return investments.instruments(
        connection.user,
        {
            instrument["ticker"]: (
                instrument.get("name"),
                instrument.get("isin"),
                instrument.get("currency") or connection.currency_code,
            )
            for instrument in described
        },
    )


def read_holdings(connection, items):
    try:
        known = {
            instrument.ticker: instrument
            for instrument in connection.user.instruments.filter(
                ticker__in=[item["ticker"] for item in items]
            )
        }
        # Held, but never traded through the API, such as shares moved in.
        found = instruments(
            connection,
            [
                {"ticker": item["ticker"]}
                for item in items
                if item["ticker"] not in known
            ],
        )
        known.update(found)
        return [
            Holding(
                instrument=known[item["ticker"]],
                quantity=Decimal(str(item["quantity"])),
                average_price=Decimal(str(item["averagePrice"])),
                current_price=Decimal(str(item["currentPrice"])),
                unrealised=(
                    None if item.get("ppl") is None else Decimal(str(item["ppl"]))
                ),
            )
            for item in items
        ]
    except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation) as error:
        raise unexpected_answer() from error


def read_time(text):
    moment = datetime.fromisoformat(text)
    if timezone.is_naive(moment):
        moment = timezone.make_aware(moment, timezone.get_fixed_timezone(0))
    return moment


def read_entry(connection, kind, item):
    try:
        occurred_at = read_time(
            item["paidOn"] if kind == DIVIDENDS else item["dateTime"]
        )
        return Entry(
            connection=connection,
            kind=kind,
            reference=item["reference"],
            type=item["type"],
            amount=Decimal(str(item["amount"])),
            currency_code=item["currency"],
            occurred_at=occurred_at,
            instrument=(item.get("instrument") or {}).get("name") or "",
        )
    except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation) as error:
        raise unexpected_answer() from error


# Importing -----------------------------------------------------------------


def waiting(connection):
    """Entries that were never imported, nor left out of an import, except
    amounts that round to zero."""
    return connection.entries.filter(
        Q(batch=None) | ~Q(batch__status=ImportBatch.IMPORTED)
    ).exclude(amount__gt=-CENT / 2, amount__lt=CENT / 2)


def currencies(connection):
    """Each currency in the history, with how many entries and trades
    wait."""
    counts = Counter(
        dict(
            waiting(connection)
            .order_by()
            .values_list("currency_code")
            .annotate(count=Count("pk"))
        )
    )
    trades = connection.portfolio.trades.order_by()
    counts.update(
        dict(
            trades.filter(booked=False)
            .values_list("currency_code")
            .annotate(count=Count("pk"))
        )
    )
    codes = set(
        connection.entries.order_by().values_list("currency_code", flat=True)
    ) | set(trades.values_list("currency_code", flat=True))
    return {code: counts.get(code, 0) for code in sorted(codes)}


@db_transaction.atomic
def link_accounts(connection, accounts):
    """accounts maps currency codes to accounts, or None to skip them. The
    linked accounts become the portfolio's investment accounts."""
    connection.linked_accounts.all().delete()
    LinkedAccount.objects.bulk_create(
        LinkedAccount(connection=connection, currency_code=code, account=account)
        for code, account in accounts.items()
        if account
    )
    chosen = [account.pk for account in accounts.values() if account]
    portfolio = connection.portfolio
    portfolio.accounts.exclude(pk__in=chosen).update(portfolio=None)
    Account.objects.filter(pk__in=chosen).update(portfolio=portfolio)


def finish(connection):
    """After a sync or a change of accounts: payments from the fetched
    history, trades booked in their accounts, money moves offered for
    import."""
    build_payments(connection)
    investments.book_trades(connection.portfolio)
    build_drafts(connection)


def build_payments(connection):
    """Dividends and interest from the entries, for the portfolio's
    reports."""
    portfolio = connection.portfolio
    known = set(portfolio.payments.values_list("reference", flat=True))
    entries = [
        entry
        for entry in connection.entries.filter(
            Q(kind=DIVIDENDS) | Q(type="INTEREST_ON_FREE_CASH")
        )
        if entry.reference not in known
    ]
    by_name = {
        instrument.name: instrument
        for instrument in connection.user.instruments.filter(
            name__in={entry.instrument for entry in entries if entry.instrument}
        )
    }
    for entry in entries:
        if entry.kind == DIVIDENDS and entry.instrument not in by_name:
            # Only paid a dividend, never traded through the API.
            by_name[entry.instrument] = investments.instruments(
                connection.user,
                {entry.instrument[:100]: (entry.instrument, "", entry.currency_code)},
            )[entry.instrument[:100]]
    Payment.objects.bulk_create(
        Payment(
            portfolio=portfolio,
            instrument=(
                by_name.get(entry.instrument) if entry.kind == DIVIDENDS else None
            ),
            reference=entry.reference,
            kind=(
                investment_constants.DIVIDEND
                if entry.kind == DIVIDENDS
                else investment_constants.INTEREST
            ),
            amount=entry.amount,
            currency_code=entry.currency_code,
            paid_at=entry.occurred_at,
        )
        for entry in entries
    )


@db_transaction.atomic
def build_drafts(connection):
    """Replaces the connection's drafts with one for each linked account
    that has something to import."""
    drafts(connection).delete()
    transfers = conversions(connection)
    for linked in connection.linked_accounts.select_related("account__currency"):
        entries = list(
            waiting(connection).filter(currency_code=linked.currency_code)[
                : parsing.MAX_ROWS
            ]
        )
        pairs = [(entry, read_row(entry)) for entry in entries]
        if not pairs:
            continue

        rows = [import_services.row_dict(row) for _entry, row in pairs]
        for row, (entry, _row) in zip(rows, pairs):
            row["fingerprint"] = fingerprint(entry)
        batch = ImportBatch(
            author=connection.user,
            account=linked.account,
            file_name=f"Trading 212 {linked.currency_code}",
        )
        import_services.review(
            batch,
            rows,
            [
                row
                for row, (entry, _row) in zip(rows, pairs)
                if entry.type in TRANSFER_TYPES
            ],
            transfers,
        )
        Entry.objects.filter(
            connection=connection, pk__in=[entry.pk for entry, _row in pairs]
        ).update(batch=batch)


def conversions(connection):
    """The other half of each currency conversion, by fingerprint. Trading
    212 reports a conversion as a withdrawal and a deposit in different
    currencies at the very same moment."""
    moments = defaultdict(list)
    for entry in connection.entries.filter(type__in=["DEPOSIT", "WITHDRAW"]):
        moments[entry.occurred_at].append(entry)
    pairs = [
        entries
        for entries in moments.values()
        if len(entries) == 2
        and entries[0].amount * entries[1].amount < 0
        and entries[0].currency_code != entries[1].currency_code
    ]

    accounts = {
        linked.currency_code: linked.account.name
        for linked in connection.linked_accounts.select_related("account")
    }
    offered = set(waiting(connection).values_list("pk", flat=True))
    imported = {
        transaction.import_fingerprint: transaction.account.name
        for transaction in import_services.unpaired(
            Transaction.objects.filter(
                author=connection.user,
                import_fingerprint__in=[
                    fingerprint(entry) for pair in pairs for entry in pair
                ],
            )
        ).select_related("account")
    }
    result = {}
    for pair in pairs:
        for entry, other in (pair, reversed(pair)):
            key = fingerprint(other)
            account = imported.get(key)
            if account is None and other.pk in offered:
                account = accounts.get(other.currency_code)
            if account is None:
                continue
            result[fingerprint(entry)] = {
                "fingerprint": key,
                "account": account,
                "date": timezone.localdate(other.occurred_at).isoformat(),
                "description": describe(other),
            }
    return result


def read_row(entry):
    amount = entry.amount.quantize(CENT, ROUND_HALF_UP)
    return parsing.ParsedRow(
        None,
        parsing.OK,
        date=timezone.localdate(entry.occurred_at),
        type=INCOME if amount > 0 else EXPENDITURE,
        amount=abs(amount),
        description=describe(entry),
        reference=entry.reference,
    )


def describe(entry):
    if entry.kind == DIVIDENDS:
        return _("Dividend: %(name)s") % {"name": entry.instrument or entry.type}
    labels = {
        "DEPOSIT": _("Trading 212 deposit"),
        "WITHDRAW": _("Trading 212 withdrawal"),
        "FEE": _("Trading 212 fee"),
        "INTEREST_ON_FREE_CASH": _("Trading 212 interest"),
    }
    return labels.get(entry.type) or "Trading 212 " + entry.type.lower().replace(
        "_", " "
    )


def fingerprint(entry):
    key = "\x1f".join(
        [
            "trading212",
            entry.connection.external_id,
            entry.kind,
            entry.reference,
        ]
    )
    return hashlib.sha256(key.encode()).hexdigest()
