from datetime import date

from django.core.management.base import BaseCommand, CommandError

from ... import bnb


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

    def handle(self, *args, **options):
        try:
            published = bnb.fetch(options["date"])
        except bnb.BNBError as error:
            raise CommandError(str(error)) from error

        if published is None:
            self.stdout.write(
                self.style.WARNING(
                    "BNB published no rates for that day. It doesn't on weekends "
                    "and holidays."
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
