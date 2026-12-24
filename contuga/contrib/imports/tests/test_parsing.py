from datetime import date
from decimal import Decimal
from pathlib import Path

from django.test import SimpleTestCase

from contuga.contrib.transactions.constants import EXPENDITURE, INCOME

from .. import parsing

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name):
    return (FIXTURES / name).read_bytes()


def read(name, currency_code="", **changes):
    table = parsing.read_table(fixture(name))
    mapping = parsing.guess_mapping(table)
    for key, value in changes.items():
        setattr(mapping, key, value)
    return table, mapping, parsing.parse_rows(table, mapping, currency_code)


def ok_rows(result):
    return [row for row in result.rows if row.status == parsing.OK]


class AmountTestCase(SimpleTestCase):
    def test_parse_amount(self):
        cases = {
            ("12.50", "."): Decimal("12.50"),
            ("-12.5", "."): Decimal("-12.50"),
            ("+3", "."): Decimal("3.00"),
            ("1,234.56", "."): Decimal("1234.56"),
            ("1 234,56", ","): Decimal("1234.56"),
            ("1.234,56", ","): Decimal("1234.56"),
            ("1 234,56", ","): Decimal("1234.56"),
            ("(12.50)", "."): Decimal("-12.50"),
            ("12,50-", ","): Decimal("-12.50"),
            ("1.000.000", ","): Decimal("1000000.00"),
            ("12.5000", "."): Decimal("12.50"),
        }
        for (text, separator), expected in cases.items():
            with self.subTest(text):
                self.assertEqual(parsing.parse_amount(text, separator), expected)

    def test_unclear_amounts_are_errors(self):
        cases = [
            ("12.5", ","),
            ("1,005", ","),
            ("12,34,56", "."),
            ("ten", "."),
            ("", "."),
            ("12 EUR", "."),
            ("1.2.3", "."),
        ]
        for text, separator in cases:
            with self.subTest(text):
                with self.assertRaises(ValueError):
                    parsing.parse_amount(text, separator)

    def test_guess_decimal_separator(self):
        cases = {
            (".", ("12.50", "-3.5")),
            (",", ("12,50", "1 234,56")),
            (",", ("1.234,56",)),
            (".", ("1,234.56", "7")),
            (".", ("1,234",)),
            (",", ("1.234", "5,5")),
            (".", ("12", "")),
        }
        for expected, values in cases:
            with self.subTest(values):
                self.assertEqual(parsing.guess_decimal_separator(values), expected)


class DateTestCase(SimpleTestCase):
    def test_one_format_fits(self):
        cases = {
            ("31.12.2026", "01.02.2026"): ["%d.%m.%Y"],
            ("2026-11-03 21:03:05",): ["%Y-%m-%d %H:%M:%S"],
            ("12/31/2026", "01/02/2026"): ["%m/%d/%Y"],
            ("31.12.26",): ["%d.%m.%y"],
        }
        for values, expected in cases.items():
            with self.subTest(values):
                self.assertEqual(parsing.date_formats(values), expected)

    def test_day_and_month_both_fit(self):
        self.assertEqual(
            parsing.date_formats(["03/04/2026", "05/06/2026"]),
            ["%d/%m/%Y", "%m/%d/%Y"],
        )

    def test_a_broken_value_doesnt_hide_the_format(self):
        self.assertEqual(
            parsing.date_formats(["31.12.2026", "31.11.2026", ""]), ["%d.%m.%Y"]
        )

    def test_nothing_fits(self):
        self.assertEqual(parsing.date_formats(["soon", ""]), [])


class ReadTableTestCase(SimpleTestCase):
    def test_utf8_and_comma(self):
        table = parsing.read_table(fixture("revolut.csv"))

        self.assertEqual((table.encoding, table.delimiter), ("utf-8-sig", ","))
        self.assertEqual(table.header_row, 0)
        self.assertEqual(table.width, 10)

    def test_windows_1251_semicolon_and_preamble(self):
        table = parsing.read_table(fixture("bank_cp1251.csv"))

        self.assertEqual((table.encoding, table.delimiter), ("cp1251", ";"))
        self.assertEqual(
            table.header,
            ["Дата", "Референция", "Контрагент", "Основание", "Дебит", "Кредит"],
        )

    def test_unsupported_encoding(self):
        with self.assertRaises(parsing.ParseError):
            parsing.read_table(b"Date,Amount\n\x98,1\n")

    def test_the_header_defaults_to_the_first_row(self):
        self.assertEqual(parsing.find_header([["a", ""], ["b", ""]]), 0)

    def test_byte_order_mark_and_quotes(self):
        table = parsing.read_table(fixture("utf8_bom.csv"))

        self.assertEqual(table.header[0], "Date")
        self.assertEqual(table.rows[1][1:3], ["Shop, Ltd", "Order 1, 2"])

    def test_files_that_cant_be_read(self):
        cases = {
            "empty": b"",
            "blank": b"\n \n",
            "binary": b"PK\x03\x04\x00\x00",
            "one column": b"a\nb\nc\n",
            "header only": b"Date,Amount,Description\n",
            "too big": b"a,b\n" * (parsing.MAX_BYTES // 4 + 1),
            "too many rows": b"Date,Amount\n" + b"01.01.2026,1\n" * 10_100,
        }
        for case, data in cases.items():
            with self.subTest(case):
                with self.assertRaises(parsing.ParseError):
                    parsing.read_table(data)


class GuessMappingTestCase(SimpleTestCase):
    def test_revolut_preset(self):
        table = parsing.read_table(fixture("revolut.csv"))

        mapping = parsing.guess_mapping(table)

        self.assertEqual(mapping.preset, "revolut")
        self.assertEqual(
            (mapping.date, mapping.description, mapping.amount, mapping.fee),
            (2, [4], 5, 6),
        )
        self.assertEqual((mapping.status, mapping.status_values), (8, ["COMPLETED"]))
        self.assertEqual((mapping.product, mapping.product_value), (1, "Current"))
        self.assertEqual(mapping.balance, 9)
        self.assertEqual(mapping.date_format, "%Y-%m-%d %H:%M:%S")
        self.assertEqual(mapping.amount_mode, parsing.SIGNED)
        self.assertEqual(mapping.missing(), [])

    def test_bulgarian_debit_and_credit(self):
        table = parsing.read_table(fixture("bank_cp1251.csv"))

        mapping = parsing.guess_mapping(table)

        self.assertEqual(mapping.header_row, 4)
        self.assertEqual(
            (mapping.date, mapping.reference, mapping.description),
            (0, 1, [2, 3]),
        )
        self.assertEqual((mapping.debit, mapping.credit), (4, 5))
        self.assertEqual(mapping.amount_mode, parsing.DEBIT_CREDIT)
        self.assertEqual(mapping.decimal_separator, ",")
        self.assertEqual(mapping.date_format, "%d.%m.%Y")
        self.assertEqual(mapping.preset, "")

    def test_ambiguous_dates_are_left_to_the_user(self):
        table = parsing.read_table(fixture("utf8_bom.csv"))

        mapping = parsing.guess_mapping(table)

        self.assertEqual(mapping.description, [1, 2])
        self.assertEqual(mapping.date_format, "")
        self.assertIn("the date format", mapping.missing())

    def test_round_trip(self):
        mapping = parsing.guess_mapping(parsing.read_table(fixture("revolut.csv")))

        data = mapping.as_dict()
        data["unknown"] = "ignored"

        self.assertEqual(parsing.Mapping.from_dict(data), mapping)

    def test_unknown_header(self):
        table = parsing.read_table(b"a,b,c\n1,2,3\n")

        mapping = parsing.guess_mapping(table)

        self.assertEqual(len(mapping.missing()), 4)


class ParseRowsTestCase(SimpleTestCase):
    def test_revolut(self):
        _table, _mapping, result = read("revolut.csv", currency_code="EUR")

        rows = ok_rows(result)
        self.assertEqual(
            [(row.line, row.type, row.amount, row.description) for row in rows],
            [
                (2, INCOME, Decimal("100.00"), "Top-up by *1234"),
                (3, EXPENDITURE, Decimal("22.36"), "Lidl"),
                (4, EXPENDITURE, Decimal("10.00"), "Transfer to Ivan Petrov"),
                (6, EXPENDITURE, Decimal("20.00"), "Exchanged to USD"),
                (6, EXPENDITURE, Decimal("0.20"), "Fee: Exchanged to USD"),
                (8, EXPENDITURE, Decimal("3.50"), "Coffee Corner"),
                (9, EXPENDITURE, Decimal("3.50"), "Coffee Corner"),
            ],
        )
        self.assertEqual(rows[1].date, date(2026, 11, 4))
        self.assertEqual(rows[1].date_text, "2026-11-04 10:00:00")
        self.assertTrue(rows[4].is_fee)
        self.assertEqual(result.warnings, [])

        skipped = {
            row.line: row.message for row in result.rows if row.status == "skipped"
        }
        self.assertEqual(
            skipped,
            {
                5: "Not completed: PENDING.",
                7: "For Savings.",
                10: "Not completed: DECLINED.",
            },
        )

    def test_another_currency_is_an_error(self):
        _table, _mapping, result = read("revolut.csv", currency_code="BGN")

        self.assertEqual(ok_rows(result), [])
        self.assertEqual(result.counts()[parsing.ERROR], 6)

    def test_debit_and_credit(self):
        _table, _mapping, result = read("bank_cp1251.csv")

        self.assertEqual(
            [
                (row.date, row.type, row.amount, row.description, row.reference)
                for row in result.rows
            ],
            [
                (
                    date(2026, 11, 3),
                    EXPENDITURE,
                    Decimal("450.00"),
                    "Мария Иванова Наем ноември",
                    "FT001",
                ),
                (
                    date(2026, 11, 5),
                    INCOME,
                    Decimal("2150.75"),
                    "Работодател ООД Заплата",
                    "FT002",
                ),
                (
                    date(2026, 11, 7),
                    EXPENDITURE,
                    Decimal("34.56"),
                    "Билла България Покупка с карта",
                    "FT003",
                ),
                (
                    date(2026, 11, 8),
                    EXPENDITURE,
                    Decimal("2.00"),
                    "Такса обслужване",
                    "FT004",
                ),
            ],
        )

    def test_inverted(self):
        _table, _mapping, result = read("bank_cp1251.csv", inverted=True)

        self.assertEqual(
            [row.type for row in result.rows],
            [INCOME, EXPENDITURE, INCOME, INCOME],
        )

    def test_signed_with_parentheses_once_the_date_format_is_chosen(self):
        _table, _mapping, result = read("utf8_bom.csv", date_format="%m/%d/%Y")

        self.assertEqual(
            [(row.date, row.type, row.amount) for row in result.rows],
            [
                (date(2026, 3, 4), EXPENDITURE, Decimal("12.50")),
                (date(2026, 5, 6), INCOME, Decimal("1234.56")),
                (date(2026, 7, 8), EXPENDITURE, Decimal("4.20")),
            ],
        )
        self.assertEqual(result.rows[0].description, "Shop, Ltd Order 1, 2")

    def test_errors_per_row(self):
        _table, mapping, result = read("broken.csv")

        self.assertEqual(mapping.date_format, "%d.%m.%Y")
        self.assertEqual(
            [(row.line, row.status, row.message) for row in result.rows],
            [
                (2, "ok", ""),
                (3, "error", "“31.11.2026” isn't a date."),
                (4, "error", "Both a debit and a credit."),
                (5, "error", "“ten” isn't an amount."),
                (6, "skipped", "The amount is zero."),
                (7, "error", "“1,005” has more than two decimals."),
            ],
        )

    def test_long_descriptions_are_cut(self):
        data = ("Date,Description,Amount\n01.01.2026," + "x " * 800 + ",1\n").encode()
        table = parsing.read_table(data)

        result = parsing.parse_rows(table, parsing.guess_mapping(table))

        self.assertEqual(len(result.rows[0].description), parsing.MAX_DESCRIPTION)

    def test_a_wrong_balance_is_reported(self):
        data = fixture("revolut.csv").replace(b"77.64", b"77.46")
        table = parsing.read_table(data)

        result = parsing.parse_rows(table, parsing.guess_mapping(table))

        self.assertEqual(len(result.warnings), 1)

    def test_an_unreadable_balance_is_left_out(self):
        data = fixture("revolut.csv").replace(b",77.64\n", b",n/a\n")
        table = parsing.read_table(data)

        result = parsing.parse_rows(table, parsing.guess_mapping(table))

        self.assertIsNone(ok_rows(result)[1].balance)
        self.assertEqual(ok_rows(result)[1].status, parsing.OK)

    def test_an_unreadable_fee_is_an_error_of_its_own(self):
        data = fixture("revolut.csv").replace(b",0.20,EUR", b",abc,EUR")
        table = parsing.read_table(data)

        result = parsing.parse_rows(table, parsing.guess_mapping(table))

        fees = [row for row in result.rows if row.is_fee]
        self.assertEqual(
            [(row.line, row.status, row.message) for row in fees],
            [(6, parsing.ERROR, "“abc” isn't an amount.")],
        )
        self.assertEqual(
            [row.description for row in ok_rows(result) if row.line == 6],
            ["Exchanged to USD"],
        )

    def test_balances_newest_first(self):
        lines = fixture("revolut.csv").decode().splitlines()
        data = "\n".join([lines[0], *reversed(lines[1:])]).encode()
        table = parsing.read_table(data)

        result = parsing.parse_rows(table, parsing.guess_mapping(table))

        self.assertEqual(result.warnings, [])
