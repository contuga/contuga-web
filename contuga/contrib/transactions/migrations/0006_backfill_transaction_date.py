from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import migrations
from django.utils import timezone


def backfill_date(apps, schema_editor):
    Transaction = apps.get_model("transactions", "Transaction")
    tz = ZoneInfo(settings.TIME_ZONE)

    for transaction in Transaction.objects.all().only("pk", "created_at").iterator():
        local_date = timezone.localtime(transaction.created_at, tz).date()
        Transaction.objects.filter(pk=transaction.pk).update(date=local_date)


class Migration(migrations.Migration):
    dependencies = [
        ("transactions", "0005_transaction_date"),
    ]

    operations = [
        migrations.RunPython(backfill_date, migrations.RunPython.noop),
    ]
