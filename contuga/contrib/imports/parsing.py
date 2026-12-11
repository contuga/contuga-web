"""Reading bank statement CSV files. Pure functions, no database: the views
and the API decide what to do with the rows."""

import csv
import io
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.utils.translation import gettext as _

from contuga.contrib.categories.models import normalize_text
from contuga.contrib.transactions.constants import EXPENDITURE, INCOME

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 10_000
MAX_DESCRIPTION = 1000
ENCODINGS = ("utf-8-sig", "cp1251")
DELIMITERS = (";", ",", "\t", "|")

DATE_FORMATS = [
    f"{day}{time}"
    for day in (
        "%d.%m.%Y",
        "%d/%m/%Y",
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%d.%m.%y",
        "%d-%m-%Y",
        "%Y.%m.%d",
    )
    for time in ("", " %H:%M:%S", " %H:%M")
]

# Header names, compared with normalize_text. The first match wins, so
# "started date" is taken over "completed date".
COLUMN_NAMES = {
    "date": [
        "date",
        "дата",
        "дата на операцията",
        "дата на транзакцията",
        "started date",
        "transaction date",
        "booking date",
        "вальор",
        "completed date",
    ],
    "amount": ["amount", "сума"],
    "debit": ["debit", "дебит"],
    "credit": ["credit", "кредит"],
    "description": [
        "description",
        "контрагент",
        "основание",
        "описание",
        "details",
        "детайли",
        "payee",
        "narrative",
    ],
    "reference": ["reference", "референция", "референтен номер"],
    "currency": ["currency", "валута"],
    "fee": ["fee", "такса"],
    "balance": ["balance", "салдо", "наличност"],
    "status": ["state", "status", "статус"],
    "product": ["product", "продукт"],
}

REVOLUT_HEADER = [
    "type",
    "product",
    "started date",
    "completed date",
    "description",
    "amount",
    "fee",
    "currency",
    "state",
    "balance",
]

SIGNED = "signed"
DEBIT_CREDIT = "debit_credit"

OK = "ok"
SKIPPED = "skipped"
ERROR = "error"


class ParseError(Exception):
    """The file as a whole can't be read."""


@dataclass
class Table:
    encoding: str
    delimiter: str
    rows: list
    header_row: int

    @property
    def header(self):
        return self.rows[self.header_row]

    @property
    def width(self):
        return len(self.header)


@dataclass
class Mapping:
    """Which column holds what, and how to read it. Columns are indexes
    into the header row."""

    header_row: int = 0
    date: int = None
    description: list = field(default_factory=list)
    amount: int = None
    debit: int = None
    credit: int = None
    reference: int = None
    currency: int = None
    fee: int = None
    balance: int = None
    status: int = None
    status_values: list = field(default_factory=list)
    product: int = None
    product_value: str = ""
    date_format: str = ""
    decimal_separator: str = "."
    inverted: bool = False
    preset: str = ""

    @property
    def amount_mode(self):
        return SIGNED if self.amount is not None else DEBIT_CREDIT

    def as_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        known = cls.__dataclass_fields__
        return cls(**{key: value for key, value in data.items() if key in known})

    def missing(self):
        """What has to be chosen before the rows can be read."""
        missing = []
        if self.date is None:
            missing.append(_("the date column"))
        if not self.description:
            missing.append(_("a description column"))
        if self.amount is None and self.debit is None and self.credit is None:
            missing.append(_("the amount column, or debit and credit"))
        if not self.date_format:
            missing.append(_("the date format"))
        return missing


@dataclass
class ParsedRow:
    line: int
    status: str
    message: str = ""
    date: object = None
    date_text: str = ""
    type: str = ""
    amount: Decimal = None
    description: str = ""
    reference: str = ""
    is_fee: bool = False
    balance: Decimal = None
    # The row as the file has it, whatever the user's language: for the
    # fingerprint.
    key: str = ""


@dataclass
class ParseResult:
    rows: list
    warnings: list

    def counts(self):
        return Counter(row.status for row in self.rows)


def decode(data):
    if len(data) > MAX_BYTES:
        raise ParseError(_("The file is larger than 2 MB."))
    if b"\x00" in data:
        raise ParseError(_("This doesn't look like a CSV file."))
    for encoding in ENCODINGS:
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise ParseError(_("The file's text encoding isn't supported."))


def sniff_delimiter(lines):
    """The delimiter that splits most lines into the same number of cells.
    A preamble of account details doesn't change the answer."""

    def score(delimiter):
        widths = [len(row) for row in csv.reader(lines, delimiter=delimiter)]
        width, count = Counter(widths).most_common(1)[0] if widths else (0, 0)
        return (count if width > 1 else 0, width)

    return max(DELIMITERS, key=score)


def find_header(rows):
    """The first row as wide as the table, with at least two filled cells."""
    width = Counter(len(row) for row in rows if any(row)).most_common(1)[0][0]
    for index, row in enumerate(rows):
        if len(row) == width and sum(1 for cell in row if cell.strip()) >= 2:
            return index
    return 0


def read_table(data):
    text, encoding = decode(data)
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise ParseError(_("The file is empty."))

    delimiter = sniff_delimiter(lines[:50])
    # Blank rows stay, so that row numbers are the file's line numbers.
    rows = [
        [cell.strip() for cell in row]
        for row in csv.reader(io.StringIO(text), delimiter=delimiter)
    ]
    filled = sum(1 for row in rows if any(row))
    if filled < 2:
        raise ParseError(_("The file has no rows to import."))
    if filled > MAX_ROWS + 50:
        raise ParseError(
            _("The file has more than %(count)d rows.") % {"count": MAX_ROWS}
        )
    if max(len(row) for row in rows) < 2:
        raise ParseError(_("This doesn't look like a CSV file."))
    return Table(encoding, delimiter, rows, find_header(rows))


def data_rows(table, header_row):
    """The rows below the header, with their line numbers counted from 1."""
    return [
        (number, row)
        for number, row in enumerate(table.rows[header_row + 1 :], header_row + 2)
        if any(row)
    ]


def cell(row, index):
    if index is None or index >= len(row):
        return ""
    return row[index]


# Numbers -------------------------------------------------------------------

GROUPING = "   '"


def guess_decimal_separator(values):
    """The separator followed by one or two digits at the end of an amount.
    Three digits mean a thousands group: amounts don't have three decimals."""
    votes = Counter()
    for value in values:
        value = value.strip().strip("()+-").rstrip("-")
        match = re.search(r"([.,])(\d+)$", value)
        if not match:
            continue
        separator, digits = match.groups()
        if len(digits) == 3:
            votes["," if separator == "." else "."] += 1
        else:
            votes[separator] += 10
    return votes.most_common(1)[0][0] if votes else "."


def parse_amount(text, decimal_separator):
    """A signed Decimal; ValueError when the text isn't a clear amount."""
    value = text.strip()
    if not value:
        raise ValueError(_("No amount."))

    negative = False
    if value.startswith("(") and value.endswith(")"):
        negative, value = True, value[1:-1].strip()
    if value.endswith("-"):
        negative, value = not negative, value[:-1].strip()
    if value[:1] in "+-":
        negative, value = negative ^ (value[0] == "-"), value[1:].strip()

    thousands = "," if decimal_separator == "." else "."
    group = re.escape(GROUPING + thousands)
    decimal = re.escape(decimal_separator)
    plain = rf"\d+(?:{decimal}\d+)?"
    grouped = rf"\d{{1,3}}(?:[{group}]\d{{3}})+(?:{decimal}\d+)?"
    if not re.fullmatch(f"{plain}|{grouped}", value):
        raise ValueError(_("“%(value)s” isn't an amount.") % {"value": text})

    digits = re.sub(f"[{group}]", "", value).replace(decimal_separator, ".")
    try:
        amount = Decimal(digits)
    except InvalidOperation:
        raise ValueError(_("“%(value)s” isn't an amount.") % {"value": text})
    if amount != amount.quantize(Decimal("0.01")):
        raise ValueError(_("“%(value)s” has more than two decimals.") % {"value": text})
    amount = amount.quantize(Decimal("0.01"))
    return -amount if negative else amount


# Dates ---------------------------------------------------------------------


def parse_date(text, date_format):
    return datetime.strptime(text.strip(), date_format).date()


def date_formats(values):
    """The formats that read the most values; a broken row doesn't hide the
    format of the rest. More than one means the user has to choose, such as
    03/04/2026 with days and months both up to 12."""
    values = [value.strip() for value in values if value.strip()]

    def fits(date_format):
        count = 0
        for value in values:
            try:
                parse_date(value, date_format)
            except ValueError:
                continue
            count += 1
        return count

    counts = {date_format: fits(date_format) for date_format in DATE_FORMATS}
    best = max(counts.values(), default=0)
    return [date_format for date_format, count in counts.items() if count == best > 0]


# Mapping -------------------------------------------------------------------


def guess_mapping(table):
    header = [normalize_text(name) for name in table.header]
    mapping = Mapping(header_row=table.header_row)

    def find(key):
        for name in COLUMN_NAMES[key]:
            if name in header:
                return header.index(name)
        return None

    for key in (
        "date",
        "amount",
        "debit",
        "credit",
        "reference",
        "currency",
        "fee",
        "balance",
        "status",
        "product",
    ):
        setattr(mapping, key, find(key))
    names = COLUMN_NAMES["description"]
    mapping.description = [index for index, name in enumerate(header) if name in names]
    if mapping.amount is not None:
        mapping.debit = mapping.credit = None

    rows = [row for _line, row in data_rows(table, table.header_row)]
    if header == REVOLUT_HEADER:
        mapping.preset = "revolut"
        mapping.status_values = ["COMPLETED"]
        products = Counter(cell(row, mapping.product) for row in rows)
        mapping.product_value = products.most_common(1)[0][0] if products else ""

    fill_formats(mapping, rows)
    return mapping


def fill_formats(mapping, rows):
    """The date format and decimal separator, read from the values."""
    if mapping.date is not None:
        formats = date_formats([cell(row, mapping.date) for row in rows])
        mapping.date_format = formats[0] if len(formats) == 1 else ""
    amount_columns = [mapping.amount, mapping.debit, mapping.credit, mapping.fee]
    mapping.decimal_separator = guess_decimal_separator(
        cell(row, column)
        for row in rows
        for column in amount_columns
        if column is not None
    )


# Rows ----------------------------------------------------------------------


def parse_rows(table, mapping, currency_code=""):
    rows = []
    for line, row in data_rows(table, mapping.header_row)[:MAX_ROWS]:
        parsed = parse_row(line, row, mapping, currency_code)
        rows.append(parsed)
        if parsed.status == OK:
            fee = parse_fee(line, row, mapping, parsed)
            if fee:
                rows.append(fee)
    return ParseResult(rows, balance_warnings(rows))


def parse_row(line, row, mapping, currency_code):
    description = " ".join(
        " ".join(cell(row, column).split())
        for column in mapping.description
        if cell(row, column)
    )[:MAX_DESCRIPTION]

    def skipped(message):
        return ParsedRow(line, SKIPPED, message, description=description)

    def error(message):
        return ParsedRow(line, ERROR, message, description=description)

    if mapping.product is not None and mapping.product_value:
        product = cell(row, mapping.product)
        if product != mapping.product_value:
            return skipped(_("For %(product)s.") % {"product": product})
    if mapping.status is not None and mapping.status_values:
        status = cell(row, mapping.status)
        if status not in mapping.status_values:
            return skipped(_("Not completed: %(status)s.") % {"status": status})

    if currency_code and mapping.currency is not None:
        currency = cell(row, mapping.currency)
        if currency and currency.upper() != currency_code.upper():
            return error(
                _("In %(currency)s, not the account's currency.")
                % {"currency": currency}
            )

    date_text = cell(row, mapping.date)
    try:
        date = parse_date(date_text, mapping.date_format)
    except ValueError:
        return error(_("“%(value)s” isn't a date.") % {"value": date_text})

    try:
        amount = signed_amount(row, mapping)
    except ValueError as reason:
        return error(str(reason))
    if mapping.inverted:
        amount = -amount
    if not amount:
        return skipped(_("The amount is zero."))

    balance = None
    if mapping.balance is not None and cell(row, mapping.balance):
        try:
            balance = parse_amount(
                cell(row, mapping.balance), mapping.decimal_separator
            )
        except ValueError:
            pass

    return ParsedRow(
        line,
        OK,
        date=date,
        date_text=date_text,
        type=INCOME if amount > 0 else EXPENDITURE,
        amount=abs(amount),
        description=description,
        reference=cell(row, mapping.reference)[:100],
        balance=balance,
        key=normalize_text(description),
    )


def signed_amount(row, mapping):
    separator = mapping.decimal_separator
    if mapping.amount is not None:
        return parse_amount(cell(row, mapping.amount), separator)

    debit, credit = cell(row, mapping.debit), cell(row, mapping.credit)
    debit = abs(parse_amount(debit, separator)) if debit else Decimal(0)
    credit = abs(parse_amount(credit, separator)) if credit else Decimal(0)
    if debit and credit:
        raise ValueError(_("Both a debit and a credit."))
    return credit - debit


def parse_fee(line, row, mapping, parsed):
    """A fee is charged on top of the amount; it becomes its own expenditure
    so that a rule can categorise fees."""
    if mapping.fee is None or not cell(row, mapping.fee):
        return None
    try:
        fee = abs(parse_amount(cell(row, mapping.fee), mapping.decimal_separator))
    except ValueError as reason:
        return ParsedRow(line, ERROR, str(reason), is_fee=True)
    if not fee:
        return None
    return ParsedRow(
        line,
        OK,
        date=parsed.date,
        date_text=parsed.date_text,
        type=EXPENDITURE,
        amount=fee,
        description=(_("Fee: %(description)s") % {"description": parsed.description})[
            :MAX_DESCRIPTION
        ],
        reference=parsed.reference,
        is_fee=True,
        key=f"fee {parsed.key}",
    )


def balance_warnings(rows):
    """A statement with a running balance can be checked: each balance is
    the previous one plus the row's change. The file may run oldest or
    newest first. A mismatch suggests a misread column."""
    changes = {}
    for row in rows:
        if row.status == OK:
            sign = 1 if row.type == INCOME else -1
            changes[row.line] = changes.get(row.line, 0) + sign * row.amount
    balanced = [
        (row.balance, changes[row.line])
        for row in rows
        if row.status == OK and not row.is_fee and row.balance is not None
    ]
    if len(balanced) < 2:
        return []

    def mismatches(ordered):
        return sum(
            1
            for (previous, _change), (balance, change) in zip(ordered, ordered[1:])
            if previous + change != balance
        )

    if min(mismatches(balanced), mismatches(balanced[::-1])) == 0:
        return []
    return [
        _(
            "The running balance doesn't add up. Check that the amount columns "
            "and the decimal separator are right."
        )
    ]
