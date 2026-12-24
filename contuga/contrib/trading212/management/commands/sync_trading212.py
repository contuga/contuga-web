import time

from django.core.management.base import BaseCommand

from ... import services
from ...client import RateLimited, Trading212Error
from ...models import Connection

# Rate limits are waited out; more refusals in a row than this give up.
MAX_REFUSALS = 5


class Command(BaseCommand):
    help = (
        "Sync every Trading 212 connection: new history, trades, holdings and "
        "today's value. Run it daily from cron; the value history only starts "
        "with the first sync."
    )

    def handle(self, *args, **options):
        failed = 0
        connections = Connection.objects.select_related("user", "portfolio")
        for connection in connections:
            try:
                self.sync(connection)
            except Trading212Error as error:
                failed += 1
                self.stderr.write(f"{connection}: {error}")
        self.stdout.write(
            self.style.SUCCESS(
                f"Synced {len(connections) - failed} of {len(connections)} "
                "Trading 212 connections."
            )
        )

    def sync(self, connection):
        services.start(connection)
        refusals = 0
        while connection.queue:
            try:
                wait = services.step(connection)
                refusals = 0
            except RateLimited as error:
                refusals += 1
                if refusals > MAX_REFUSALS:
                    raise
                wait = error.wait
            connection.refresh_from_db()
            if connection.queue and wait:
                time.sleep(wait)
        services.finish(connection)
