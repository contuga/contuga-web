from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase, TestCase

from contuga.mixins import TestMixin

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


class StoreTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.euro = self.create_currency(name="Euro", code="EUR")
        self.dollar = self.create_currency(name="US Dollar", code="usd")
        self.pound = self.create_currency(name="Pound", code="GBP")
        self.lev = self.create_currency(name="Lev", code="BGN")
        self.unknown = self.create_currency(name="Bitcoin", code="BTC")
        self.user.settings.base_currency = self.euro
        self.user.settings.save()

    def rates(self):
        return {
            (rate.from_currency.code, rate.to_currency.code): rate.rate
            for rate in ExchangeRate.objects.filter(author=self.user)
        }

    def test_rates_into_the_base_currency(self):
        result = bnb.store(bnb.parse(EURO_CSV))

        self.assertEqual(len(result.created), 3)
        self.assertEqual(
            self.rates(),
            {
                ("usd", "EUR"): Decimal("0.9219988936"),
                ("GBP", "EUR"): Decimal("1.1977482333"),
                ("BGN", "EUR"): Decimal("0.5112918812"),
            },
        )
        self.assertEqual({rate.date for rate in result.created}, {date(2026, 12, 8)})

    def test_cross_rates_for_another_base_currency(self):
        self.user.settings.base_currency = self.dollar
        self.user.settings.save()

        bnb.store(bnb.parse(LEV_CSV))

        self.assertEqual(
            self.rates(),
            {
                ("EUR", "usd"): Decimal("1.1645033759"),
                ("GBP", "usd"): Decimal("1.3343713160"),
                ("BGN", "usd"): Decimal("0.5954011217"),
            },
        )

    def test_existing_rates_are_kept(self):
        ExchangeRate.objects.create(
            author=self.user,
            from_currency=self.euro,
            to_currency=self.dollar,
            rate=Decimal("1.1"),
            date=date(2026, 12, 8),
        )

        result = bnb.store(bnb.parse(EURO_CSV))

        self.assertEqual(len(result.created), 2)
        self.assertNotIn(("usd", "EUR"), self.rates())

    def test_weak_currencies_keep_their_precision(self):
        self.create_currency(name="Rupiah", code="IDR")

        bnb.store(bnb.parse(EURO_CSV))

        self.assertEqual(self.rates()[("IDR", "EUR")], Decimal("0.0000501127"))

    def test_rates_too_small_to_store(self):
        tiny = self.create_currency(name="Tiny", code="TNY")
        published = bnb.PublishedRates(
            date=date(2026, 12, 8),
            quote="EUR",
            values={"EUR": Decimal("1"), "TNY": Decimal("0.00000000001")},
        )

        result = bnb.store(published)

        self.assertEqual([currency for currency, _ in result.too_small], [tiny])
        self.assertNotIn(("TNY", "EUR"), self.rates())

    def test_only_users_with_a_base_currency(self):
        other_user = self.create_user(email="richard.roe@example.com")
        self.create_currency(name="US Dollar", code="USD", author=other_user)

        bnb.store(bnb.parse(EURO_CSV))

        self.assertFalse(ExchangeRate.objects.filter(author=other_user).exists())

    def test_for_one_user(self):
        other_user = self.create_user(email="richard.roe@example.com")
        other_euro = self.create_currency(name="Euro", code="EUR", author=other_user)
        self.create_currency(name="US Dollar", code="USD", author=other_user)
        other_user.settings.base_currency = other_euro
        other_user.settings.save()

        bnb.store(bnb.parse(EURO_CSV), user=other_user)

        self.assertFalse(ExchangeRate.objects.filter(author=self.user).exists())
        self.assertTrue(ExchangeRate.objects.filter(author=other_user).exists())

    def test_base_currency_bnb_doesnt_cover(self):
        self.user.settings.base_currency = self.unknown
        self.user.settings.save()

        result = bnb.store(bnb.parse(EURO_CSV))

        self.assertEqual(result.created, [])
