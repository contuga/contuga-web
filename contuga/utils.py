import csv
import json
import re
from uuid import UUID


class UUIDEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, UUID):
            # if the obj is uuid, we simply return the value of uuid
            return str(obj)
        return json.JSONEncoder.default(self, obj)


FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
PLAIN_NUMBER = re.compile(r"^[+-]?\d+(\.\d+)?$")


def csv_safe(value):
    """A spreadsheet runs a cell that starts with =, +, - or @ as a formula,
    so text from outside (a bank statement, a description) could run one when
    an export is opened. A leading apostrophe makes the cell plain text.
    Plain numbers stay numeric."""
    if (
        isinstance(value, str)
        and value.startswith(FORMULA_PREFIXES)
        and not PLAIN_NUMBER.match(value)
    ):
        return "'" + value
    return value


class SafeCSVWriter:
    """csv.writer with csv_safe applied to every cell."""

    def __init__(self, file):
        self.writer = csv.writer(file)

    def writerow(self, row):
        return self.writer.writerow([csv_safe(cell) for cell in row])

    def writerows(self, rows):
        for row in rows:
            self.writerow(row)
