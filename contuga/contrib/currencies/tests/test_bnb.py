from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase, TestCase

from .. import bnb
from ..models import ExchangeRate

# Trimmed copies of BNB's files, fetched on 2026-12-09.
EURO_CSV = (
    "﻿Валутни курсове на чуждестранни валути за   08.12.2026\n"
    "Date,Наименование,Код,Чуждестранна валута за едно евро,"
    "Евро за единица чуждестранна валута\n"
    "08.12.2026,Щатски долар,USD,1.0846,0.9220\n"
    "08.12.2026,Японска йена,JPY,174.25,0.005739\n"
    "08.12.2026,Британска лира,GBP,0.83490,1.1977\n"
    "08.12.2026,Индонезийска рупия,IDR,19955.01,0.00005011\n"
)
LEV_CSV = (
    "﻿Курсове на българския лев към отделни чуждестранни валути и цена на "
    "златото, валидни за 05.12.2025\n"
    "Date,Наименование,Код,За единица валута/злато,Лева (BGN),"
    "Обратен курс: за един лев\n"
    "05.12.2025,Британска лира,GBP,1,2.24113,0.446203\n"
    "05.12.2025,Японска йена,JPY,100,1.082,92.4214\n"
    "05.12.2025,Руска рубла,RUB,n/a,n/a,n/a\n"
    "05.12.2025,Щатски долар,USD,1,1.67954,0.595401\n"
)
WEEKEND_CSV = "﻿\n \n \n"


class ParseTestCase(SimpleTestCase):
    def test_rates_against_the_euro(self):
        published = bnb.parse(EURO_CSV)

        self.assertEqual(published.date, date(2026, 12, 8))
        self.assertEqual(published.quote, "EUR")
        self.assertEqual(published.values["EUR"], Decimal("1"))
        self.assertAlmostEqual(published.values["USD"], Decimal("0.921999"), places=6)
        self.assertAlmostEqual(published.values["JPY"], Decimal("0.005739"), places=6)
        self.assertAlmostEqual(published.values["BGN"], Decimal("0.511292"), places=6)

    def test_rates_against_the_lev(self):
        published = bnb.parse(LEV_CSV)

        self.assertEqual(published.date, date(2025, 12, 5))
        self.assertEqual(published.quote, "BGN")
        self.assertEqual(published.values["GBP"], Decimal("2.24113"))
        # Quoted per 100 yen.
        self.assertEqual(published.values["JPY"], Decimal("0.01082"))
        self.assertEqual(published.values["EUR"], Decimal("1.95583"))
        self.assertNotIn("RUB", published.values)

    def test_nothing_published(self):
        self.assertIsNone(bnb.parse(WEEKEND_CSV))
        self.assertIsNone(bnb.parse(""))

    def test_short_rows_are_skipped(self):
        published = bnb.parse(EURO_CSV + "08.12.2026,Broken\n")

        self.assertEqual(published.date, date(2026, 12, 8))
        self.assertNotIn("BROKEN", published.values)
        self.assertIn("USD", published.values)

    def test_nothing_published_for_any_currency(self):
        header = EURO_CSV.split("\n")[1]
        unpublished = "08.12.2026,Руска рубла,RUB,n/a,n/a\n"

        self.assertIsNone(bnb.parse(f"{header}\n{unpublished}"))


class DownloadTestCase(SimpleTestCase):
    def response(self, body, content_type="application/csv;charset=UTF-8"):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.headers = {"Content-Type": content_type}
        response.read.return_value = body.encode("utf-8")
        return response

    @mock.patch("contuga.contrib.currencies.bnb.urlopen")
    def test_downloads_the_days_csv(self, urlopen):
        urlopen.return_value = self.response(EURO_CSV)

        text = bnb.download(date(2026, 12, 8))

        self.assertTrue(text.startswith("Валутни курсове"))
        url = urlopen.call_args.args[0].full_url
        self.assertIn("firstDays=08&firstMonths=12&firstYear=2026", url)
        self.assertIn("type=CSV", url)

    @mock.patch("contuga.contrib.currencies.bnb.urlopen")
    def test_days_without_rates_get_the_html_page(self, urlopen):
        urlopen.return_value = self.response(
            "<html><body><p>Няма данни по избраните критерии</p></body></html>",
            content_type="text/html;charset=utf-8",
        )

        text = bnb.download(date(2026, 12, 6))

        self.assertEqual(text, "")
        self.assertIsNone(bnb.parse(text))

    @mock.patch("contuga.contrib.currencies.bnb.urlopen")
    def test_errors(self, urlopen):
        cases = {
            "unreachable": OSError("timed out"),
            "not a CSV": self.response("<html>", content_type="text/html"),
        }

        for case, outcome in cases.items():
            with self.subTest(case):
                if isinstance(outcome, Exception):
                    urlopen.side_effect = outcome
                else:
                    urlopen.side_effect = None
                    urlopen.return_value = outcome

                with self.assertRaises(bnb.BNBError):
                    bnb.download(date(2026, 12, 8))


class StoreTestCase(TestCase):
    def test_all_rates_are_saved_once_in_euro(self):
        self.assertEqual(bnb.store(bnb.parse(EURO_CSV)), 5)
        self.assertEqual(bnb.store(bnb.parse(EURO_CSV)), 0)
        self.assertEqual(bnb.store(bnb.parse(LEV_CSV)), 4)

        rates = {
            (rate.code, rate.date): rate.rate for rate in ExchangeRate.objects.all()
        }
        euro_day, lev_day = date(2026, 12, 8), date(2025, 12, 5)
        self.assertEqual(
            set(rates),
            {(code, euro_day) for code in ("USD", "JPY", "GBP", "IDR", "BGN")}
            | {(code, lev_day) for code in ("USD", "JPY", "GBP", "BGN")},
        )
        self.assertAlmostEqual(rates["USD", euro_day], Decimal("0.921999"), places=6)
        self.assertAlmostEqual(rates["USD", lev_day], Decimal("0.858735"), places=6)
        # Weak currencies keep their precision.
        self.assertEqual(rates["IDR", euro_day], Decimal("0.00005011272858"))

    def test_rates_that_round_to_zero_are_left_out(self):
        published = bnb.PublishedRates(
            date=date(2026, 12, 8),
            quote="EUR",
            values={"EUR": Decimal("1"), "TNY": Decimal("0.000000000000001")},
        )

        self.assertEqual(bnb.store(published), 0)
        self.assertFalse(ExchangeRate.objects.exists())
