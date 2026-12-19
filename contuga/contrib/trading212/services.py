"""Syncing a Trading 212 account: its history is fetched a page at a time,
because of the API's rate limits, then offered as draft imports."""

import hashlib
from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.translation import gettext as _

from contuga.contrib.imports import parsing
from contuga.contrib.imports import services as import_services
from contuga.contrib.imports.models import ImportBatch
from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.contrib.transactions.models import Transaction

from .client import Client, unexpected_answer
from .models import Connection, Entry, LinkedAccount

CASH = "cash"
TRANSACTIONS = "transactions"
DIVIDENDS = "dividends"
FULL_PASS = [[CASH, ""], [TRANSACTIONS, ""], [DIVIDENDS, ""]]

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
    connection.save()
    return connection


@db_transaction.atomic
def disconnect(connection):
    """Forgets the keys and the fetched history. Imported transactions
    stay."""
    drafts(connection).delete()
    connection.delete()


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
            connection.total = cash["total"]
            connection.free = cash["free"]
            connection.invested = cash["invested"]
            connection.profit = cash["ppl"]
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


def read_entry(connection, kind, item):
    try:
        occurred_at = datetime.fromisoformat(
            item["paidOn"] if kind == DIVIDENDS else item["dateTime"]
        )
        if timezone.is_naive(occurred_at):
            occurred_at = timezone.make_aware(
                occurred_at, timezone.get_fixed_timezone(0)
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
    """Each currency in the history, with how many entries wait."""
    counts = dict(
        waiting(connection)
        .order_by()
        .values_list("currency_code")
        .annotate(count=Count("pk"))
    )
    codes = connection.entries.order_by().values_list("currency_code", flat=True)
    return {code: counts.get(code, 0) for code in sorted(set(codes))}


@db_transaction.atomic
def link_accounts(connection, accounts):
    """accounts maps currency codes to accounts, or None to skip them."""
    connection.linked_accounts.all().delete()
    LinkedAccount.objects.bulk_create(
        LinkedAccount(connection=connection, currency_code=code, account=account)
        for code, account in accounts.items()
        if account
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
