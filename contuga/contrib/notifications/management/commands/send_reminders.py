from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from contuga.contrib.imports.models import ImportBatch

from ...emails import send_digest
from ...reminders import create_reminders

# Notices older than this aren't emailed, for example ones from before a user
# turned email reminders on.
EMAIL_WITHIN = timedelta(days=7)


class Command(BaseCommand):
    help = (
        "Create reminders for budgets and upcoming recurring payments, and email "
        "them to users who turned email reminders on. Run it daily from cron."
    )

    def handle(self, *args, **options):
        if settings.SITE_URL.startswith("http://localhost") and not settings.DEBUG:
            raise CommandError(
                "Set the SITE_URL environment variable, so the emails link to "
                "the site."
            )

        users = (
            get_user_model().objects.filter(is_active=True).select_related("settings")
        )
        created = emailed = 0
        for user in users:
            created += len(create_reminders(user))
            if not user.settings.email_reminders:
                continue

            notices = list(
                user.notifications.filter(
                    emailed_at__isnull=True,
                    created_at__gte=timezone.now() - EMAIL_WITHIN,
                ).order_by("created_at")
            )
            if notices:
                send_digest(user, notices)
                emailed += 1

        # Unfinished statement imports keep the file's contents; a day is enough.
        drafts, _deleted = ImportBatch.objects.stale_drafts().delete()

        self.stdout.write(
            self.style.SUCCESS(
                f"Created {created} reminders and emailed {emailed} users. "
                f"Deleted {drafts} unfinished imports."
            )
        )
