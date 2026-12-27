from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("currencies", "0002_currency_author"),
    ]

    operations = [
        migrations.CreateModel(
            name="ExchangeRate",
            fields=[
                (
                    "id",
                    models.AutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("code", models.CharField(max_length=3, verbose_name="ISO code")),
                ("date", models.DateField(verbose_name="Date")),
                (
                    "rate",
                    models.DecimalField(
                        decimal_places=14,
                        help_text="How much one unit is worth in euro.",
                        max_digits=24,
                        verbose_name="Rate",
                    ),
                ),
            ],
            options={
                "verbose_name": "Exchange rate",
                "verbose_name_plural": "Exchange rates",
                "ordering": ["-date", "code"],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("code", "date"), name="unique_exchange_rate_per_day"
                    )
                ],
            },
        ),
    ]
