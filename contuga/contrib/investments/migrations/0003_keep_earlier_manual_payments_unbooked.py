from django.db import migrations


def keep_unbooked(apps, schema_editor):
    # Users were told to record these in the account themselves; booking
    # them now would count the money twice.
    Payment = apps.get_model("investments", "Payment")
    Payment.objects.filter(portfolio__provider="manual", booked=False).update(
        booked=True
    )


class Migration(migrations.Migration):

    dependencies = [
        ("investments", "0002_payment_booking"),
    ]

    operations = [
        migrations.RunPython(keep_unbooked, migrations.RunPython.noop),
    ]
