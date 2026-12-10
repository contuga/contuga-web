import time
from datetime import date, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from ... import bnb

# Between days when fetching a range, to go easy on BNB's site.
PAUSE_SECONDS = 1


class Command(BaseCommand):
    help = (
        "Fetch the exchange rates published by the Bulgarian National Bank and "
        "save them for every user with a base currency."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            type=date.fromisoformat,
            help="The day to fetch, as YYYY-MM-DD. Defaults to today.",
        )
        parser.add_argument(
            "--from",
            dest="from_date",
            type=date.fromisoformat,
            help="Fetch every working day from this date, as YYYY-MM-DD, to fill "
            "in past rates. Use with --to.",
        )
        parser.add_argument(
            "--to",
            dest="to_date",
            type=date.fromisoformat,
            help="The last day of a --from range. Defaults to today.",
        )

    def handle(self, *args, **options):
        if options["from_date"]:
            if options["date"]:
                raise CommandError("Use either --date or --from and --to.")
            self.fetch_range(
                options["from_date"], options["to_date"] or timezone.localdate()
            )
            return

        if options["to_date"]:
            raise CommandError("--to needs --from.")

        try:
            self.fetch_day(options["date"])
        except bnb.BNBError as error:
            raise CommandError(str(error)) from error

    def fetch_range(self, start, end):
        if start > end:
            raise CommandError("--from has to be before --to.")

        # BNB doesn't publish on weekends; holidays come back empty.
        days = [
            start + timedelta(days=offset)
            for offset in range((end - start).days + 1)
            if (start + timedelta(days=offset)).weekday() < 5
        ]
        failed = []
        for index, day in enumerate(days):
            if index:
                time.sleep(PAUSE_SECONDS)
            try:
                self.fetch_day(day)
            except bnb.BNBError as error:
                failed.append(day)
                self.stdout.write(self.style.ERROR(f"{day}: {error}"))

        if failed:
            raise CommandError(
                f"Couldn't fetch {len(failed)} of {len(days)} days: "
                + ", ".join(str(day) for day in failed)
            )

    def fetch_day(self, day):
        published = bnb.fetch(day)

        if published is None:
            self.stdout.write(
                self.style.WARNING(
                    f"{day or 'Today'}: BNB published no rates. It doesn't on "
                    "weekends and holidays."
                )
            )
            return

        result = bnb.store(published)

        for currency, rate in result.too_small:
            self.stdout.write(
                self.style.WARNING(
                    f"Skipped {currency.code} for {currency.author}: the rate "
                    f"{rate} rounds to zero."
                )
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"Saved {len(result.created)} exchange rates for {published.date}."
            )
        )
