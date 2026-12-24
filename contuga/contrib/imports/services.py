"""The import flow, shared by the pages and the API: start a draft from an
upload, read its rows, then import or undo them."""

from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction as db_transaction
from django.utils import timezone

from contuga.contrib.accounts.signals import recalculate_balances
from contuga.contrib.categories import constants as category_constants
from contuga.contrib.categories import rules
from contuga.contrib.categories.models import Category, CategoryRule
from contuga.contrib.receipts.rate_limit import hit_rate_limit
from contuga.contrib.tags.models import Tag
from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.contrib.transactions.models import Transaction

from . import parsing
from .models import ImportBatch, ImportProfile, fingerprints

NEW = "new"
DUPLICATE = "duplicate"
MAYBE_ENTERED = "maybe_entered"
TRANSFER = "transfer"
SKIPPED = parsing.SKIPPED
ERROR = parsing.ERROR

MAYBE_ENTERED_DAYS = 3
TRANSFER_DAYS = 2


class RateLimited(Exception):
    pass


def start(user, account, upload):
    """A draft batch from an uploaded file. The rows are read straight away
    when the columns are known: from the account's last import, a preset or
    clear header names. ParseError when the file can't be read."""
    if not hit_rate_limit("import", user, settings.IMPORT_RATE_LIMIT):
        raise RateLimited
    ImportBatch.objects.filter(author=user).stale_drafts().delete()

    table = parsing.read_table(upload.read(parsing.MAX_BYTES + 1))
    mapping = profile_mapping(account, table) or parsing.guess_mapping(table)
    batch = ImportBatch.objects.create(
        author=user,
        account=account,
        file_name=(upload.name or "")[:255],
        table=table.rows,
        mapping=mapping.as_dict(),
    )
    if not mapping.missing():
        prepare(batch)
    return batch


def profile_mapping(account, table):
    """The account's last mapping, when the file has the same header."""
    profile = ImportProfile.objects.filter(account=account).first()
    if profile is None:
        return None
    mapping = parsing.Mapping.from_dict(profile.mapping)
    rows = table.rows
    if mapping.header_row >= len(rows):
        return None
    if rows[mapping.header_row] != profile.mapping.get("header"):
        return None
    return mapping


def get_table(batch):
    return parsing.Table("", "", batch.table, batch.mapping.get("header_row", 0))


def get_mapping(batch):
    return parsing.Mapping.from_dict(batch.mapping)


def prepare(batch, mapping=None):
    """Reads the rows with the batch's mapping and works out what each one
    is: new, already imported, maybe entered by hand, skipped or an error.
    New rows get the category their rule suggests."""
    if mapping is not None:
        batch.mapping = mapping.as_dict()
    mapping = get_mapping(batch)
    currency = batch.account.currency
    result = parsing.parse_rows(
        get_table(batch), mapping, currency.code if currency else ""
    )

    readable = [row for row in result.rows if row.status == parsing.OK]
    rows = [row_dict(row) for row in result.rows]
    ok_dicts = [row for row in rows if row["status"] == parsing.OK]
    for row, fingerprint in zip(ok_dicts, fingerprints(batch.account, readable)):
        row["fingerprint"] = fingerprint

    batch.warnings = result.warnings
    return review(batch, rows, ok_dicts)


def review(batch, rows, transferable, known_transfers=None):
    """Marks the rows for the preview and saves the draft. Only the
    transferable ones are compared with the user's other accounts.
    known_transfers maps fingerprints to the other half of a transfer that
    needs no guessing; those are linked unless the user objects."""
    readable = [row for row in rows if row["status"] == parsing.OK]
    classify(batch.account, readable)
    for row in readable:
        transfer = (known_transfers or {}).get(row["fingerprint"])
        if transfer and row["state"] == NEW:
            row["state"], row["transfer"], row["link"] = TRANSFER, transfer, True
    find_transfers(batch.account, transferable)
    suggest(batch.author, batch.account, readable)

    batch.rows = rows
    batch.counts = count(rows)
    batch.save()
    return batch


def row_dict(row):
    return {
        "line": row.line,
        "status": row.status,
        "state": row.status if row.status != parsing.OK else NEW,
        "message": row.message,
        "date": row.date.isoformat() if row.date else None,
        "type": row.type,
        "amount": str(row.amount) if row.amount is not None else None,
        "description": row.description,
        "reference": row.reference,
        "is_fee": row.is_fee,
        "fingerprint": None,
        "match": None,
        "transfer": None,
        "link": False,
        "category": None,
        "rule": None,
        "tags": [],
        "include": row.status == parsing.OK,
    }


def classify(account, rows):
    known = set(
        Transaction.objects.filter(
            account=account,
            import_fingerprint__in=[row["fingerprint"] for row in rows],
        ).values_list("import_fingerprint", flat=True)
    )
    for row in rows:
        if row["fingerprint"] in known:
            row["state"], row["include"] = DUPLICATE, False

    new = [row for row in rows if row["state"] == NEW]
    if not new:
        return
    dates = [date.fromisoformat(row["date"]) for row in new]
    window = timedelta(days=MAYBE_ENTERED_DAYS)
    by_hand = list(
        Transaction.objects.filter(
            account=account,
            import_fingerprint__isnull=True,
            date__gte=min(dates) - window,
            date__lte=max(dates) + window,
        ).order_by("date", "created_at")
    )
    for row, row_date in zip(new, dates):
        match = next(
            (
                existing
                for existing in by_hand
                if existing.type == row["type"]
                and existing.amount == Decimal(row["amount"])
                and abs(existing.date - row_date) <= window
            ),
            None,
        )
        if match is None:
            continue
        by_hand.remove(match)
        row["state"], row["include"] = MAYBE_ENTERED, False
        row["match"] = {
            "pk": str(match.pk),
            "date": match.date.isoformat(),
            "description": match.description,
        }


def unpaired(transactions):
    """Neither a half of a transfer, nor a trade, which can't become one."""
    return transactions.filter(
        expenditure_counterpart__isnull=True,
        income_counterpart__isnull=True,
        trade__isnull=True,
    )


def find_transfers(account, rows):
    """A new row whose opposite, with the same amount, is in another of the
    user's accounts in the same currency within two days: probably the
    other half of a transfer. Linking it instead of importing a plain
    income or expenditure keeps the money from being counted twice."""
    new = [row for row in rows if row["state"] == NEW]
    if not new:
        return
    dates = [date.fromisoformat(row["date"]) for row in new]
    window = timedelta(days=TRANSFER_DAYS)
    candidates = list(
        unpaired(
            Transaction.objects.filter(
                author=account.owner,
                account__currency=account.currency_id,
                date__gte=min(dates) - window,
                date__lte=max(dates) + window,
            ).exclude(account=account)
        )
        .select_related("account")
        .order_by("date", "created_at")
    )
    for row, row_date in zip(new, dates):
        opposite = EXPENDITURE if row["type"] == INCOME else INCOME
        match = next(
            (
                existing
                for existing in candidates
                if existing.type == opposite
                and existing.amount == Decimal(row["amount"])
                and abs(existing.date - row_date) <= window
            ),
            None,
        )
        if match is None:
            continue
        candidates.remove(match)
        row["state"] = TRANSFER
        row["transfer"] = {
            "pk": str(match.pk),
            "account": match.account.name,
            "date": match.date.isoformat(),
            "description": match.description,
        }


def suggest(user, account, rows):
    rule_set = rules.RuleSet(user)
    for row in rows:
        rule = rule_set.match(
            row["description"],
            row["type"],
            account=account,
            amount=Decimal(row["amount"]),
        )
        if rule is not None:
            row["rule"] = rule.pk
            row["category"] = str(rule.category_id)
            row["tags"] = [str(tag.pk) for tag in rule.tags.all()]


def count(rows):
    counts = {}
    for row in rows:
        counts[row["state"]] = counts.get(row["state"], 0) + 1
    return counts


def importable(row):
    return row["status"] == parsing.OK and row["state"] != DUPLICATE


@db_transaction.atomic
def commit(batch, choices, tag_name=""):
    """Imports the chosen rows: choices maps a row's index to (include,
    category id or None, link as a transfer). Rows imported since the
    preview are left out. Returns the transactions created."""
    batch = ImportBatch.objects.select_for_update().get(pk=batch.pk)
    if batch.status != ImportBatch.DRAFT:
        raise ValueError("Only a draft can be imported.")
    user, account = batch.author, batch.account

    categories = {
        str(category.pk): category for category in Category.objects.filter(author=user)
    }
    chosen = []
    for index, row in enumerate(batch.rows):
        include, category_id, link = choices.get(
            index, (row["include"], row["category"], row["link"])
        )
        if include and importable(row):
            row = {**row, "link": bool(link and row["transfer"])}
            category = None if row["link"] else categories.get(category_id)
            chosen.append((row, fitting(category, row["type"])))

    known = set(
        Transaction.objects.filter(
            account=account,
            import_fingerprint__in=[row["fingerprint"] for row, _category in chosen],
        ).values_list("import_fingerprint", flat=True)
    )
    chosen = [(row, cat) for row, cat in chosen if row["fingerprint"] not in known]

    created = Transaction.objects.bulk_create(
        [
            Transaction(
                author=user,
                account=account,
                type=row["type"],
                amount=Decimal(row["amount"]),
                date=date.fromisoformat(row["date"]),
                description=row["description"],
                category=category,
                import_batch=batch,
                import_fingerprint=row["fingerprint"],
            )
            for row, category in chosen
        ]
    )
    link_transfers(user, created, chosen)
    add_tags(user, created, chosen, tag_name)
    record_rule_hits(chosen)
    recalculate_balances(user)

    if batch.table:
        header = batch.table[batch.mapping.get("header_row", 0)]
        ImportProfile.objects.update_or_create(
            account=account,
            defaults={"author": user, "mapping": {**batch.mapping, "header": header}},
        )

    batch.status = ImportBatch.IMPORTED
    batch.imported_at = timezone.now()
    batch.counts = {**count(batch.rows), "imported": len(created)}
    batch.table = []
    batch.rows = []
    batch.save()
    return created


def link_transfers(user, created, chosen):
    """Pairs each row the user linked with the other half of the transfer,
    if that is still unpaired. A half known by its fingerprint may not be
    imported yet; importing it makes the link."""
    for transaction, (row, _category) in zip(created, chosen):
        if not row["link"]:
            continue
        transfer = row["transfer"]
        if transfer.get("fingerprint"):
            lookup = {"import_fingerprint": transfer["fingerprint"]}
        else:
            lookup = {"pk": transfer["pk"]}
        other = unpaired(Transaction.objects.filter(author=user, **lookup)).first()
        if other is None or other.type == transaction.type:
            continue
        if transaction.type == INCOME:
            Transaction.objects.filter(pk=transaction.pk).update(
                expenditure_counterpart=other
            )
        else:
            Transaction.objects.filter(pk=other.pk).update(
                expenditure_counterpart=transaction
            )


def fitting(category, transaction_type):
    if category is None:
        return None
    if category.transaction_type in (category_constants.ALL, transaction_type):
        return category
    return None


def add_tags(user, created, chosen, tag_name):
    batch_tag = None
    if tag_name.strip():
        batch_tag, _created = Tag.objects.get_or_create(
            author=user, name=tag_name.strip()[:254]
        )
    own_tags = {
        str(pk) for pk in Tag.objects.filter(author=user).values_list("pk", flat=True)
    }
    links = []
    for transaction, (row, _category) in zip(created, chosen):
        tag_ids = {pk for pk in row["tags"] if pk in own_tags}
        if batch_tag:
            tag_ids.add(str(batch_tag.pk))
        links += [
            Transaction.tags.through(transaction_id=transaction.pk, tag_id=tag_id)
            for tag_id in tag_ids
        ]
    Transaction.tags.through.objects.bulk_create(links)


def record_rule_hits(chosen):
    """A rule counts as used when its category was kept."""
    used = [
        row["rule"]
        for row, category in chosen
        if row["rule"] and category and str(category.pk) == row["category"]
    ]
    rules.record_hits(CategoryRule(pk=pk) for pk in used)


def changed_since_import(batch):
    """The batch's transactions edited after the import or made part of a
    transfer: undoing deletes them too."""
    grace = batch.imported_at + timedelta(seconds=5)
    return [
        transaction
        for transaction in batch.transactions.select_related("category")
        if transaction.updated_at > grace or transaction.is_part_of_transfer
    ]


@db_transaction.atomic
def undo(batch):
    batch = ImportBatch.objects.select_for_update().get(pk=batch.pk)
    if not batch.can_undo:
        raise ValueError("This import can't be undone.")
    imported = batch.transactions.all()
    # A transfer pairs an imported transaction with one the user entered;
    # the user's own half stays, as a plain transaction.
    Transaction.objects.filter(expenditure_counterpart__in=imported).exclude(
        import_batch=batch
    ).update(expenditure_counterpart=None)
    deleted = imported.count()
    imported.delete()
    batch.status = ImportBatch.UNDONE
    batch.undone_at = timezone.now()
    batch.counts = {**batch.counts, "undone": deleted}
    batch.save()
    return deleted
