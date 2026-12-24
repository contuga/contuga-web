import django.db.models.deletion
from django.db import migrations, models


def create_portfolios(apps, schema_editor):
    """Each connection gets a portfolio, with the value it last read, and
    its linked accounts become that portfolio's investment accounts."""
    Connection = apps.get_model("trading212", "Connection")
    Portfolio = apps.get_model("investments", "Portfolio")
    Currency = apps.get_model("currencies", "Currency")
    Account = apps.get_model("accounts", "Account")

    for connection in Connection.objects.all():
        portfolio = Portfolio.objects.create(
            owner_id=connection.user_id,
            name="Trading 212",
            provider="trading212",
            currency=Currency.objects.filter(
                author_id=connection.user_id,
                code__iexact=connection.currency_code,
            ).first(),
            total=connection.total,
            cash=connection.free,
            invested=connection.invested,
            unrealised=connection.profit,
            synced_at=connection.last_synced_at,
        )
        connection.portfolio = portfolio
        connection.save(update_fields=["portfolio"])
        Account.objects.filter(
            pk__in=connection.linked_accounts.values("account")
        ).update(portfolio=portfolio)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0004_account_portfolio"),
        ("currencies", "0001_initial"),
        ("investments", "0001_initial"),
        ("trading212", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="connection",
            name="portfolio",
            field=models.OneToOneField(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="trading212",
                to="investments.portfolio",
            ),
        ),
        migrations.RunPython(create_portfolios, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="connection",
            name="portfolio",
            field=models.OneToOneField(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="trading212",
                to="investments.portfolio",
            ),
        ),
        migrations.RemoveField(model_name="connection", name="free"),
        migrations.RemoveField(model_name="connection", name="invested"),
        migrations.RemoveField(model_name="connection", name="profit"),
        migrations.RemoveField(model_name="connection", name="total"),
    ]
