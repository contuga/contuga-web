from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from contuga.contrib.accounts.models import Account
from contuga.contrib.currencies.models import Currency


class ConnectionPortfolioMigrationTests(TransactionTestCase):
    migrate_from = [("trading212", "0001_initial")]
    migrate_to = [("trading212", "0002_connection_portfolio")]

    def tearDown(self):
        # Later tests share the database, so leave it on the latest schema.
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_each_connection_gets_a_portfolio_with_its_accounts(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps
        Connection = old_apps.get_model("trading212", "Connection")
        LinkedAccount = old_apps.get_model("trading212", "LinkedAccount")

        user = get_user_model().objects.create_user(
            email="john.doe@example.com", password="password"
        )
        euro = Currency.objects.create(name="Euro", code="EUR", author=user)
        linked = Account.objects.create(name="Broker", currency=euro, owner=user)
        other = Account.objects.create(name="Bank", currency=euro, owner=user)
        old = Connection.objects.create(
            user_id=user.pk,
            encrypted_key_id="x",
            encrypted_secret="y",
            external_id="7",
            currency_code="eur",
            total=Decimal("100.50"),
            free=Decimal("10"),
            invested=Decimal("90"),
            profit=Decimal("0.50"),
        )
        LinkedAccount.objects.create(
            connection_id=old.pk, currency_code="EUR", account_id=linked.pk
        )

        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)
        new_apps = executor.loader.project_state(self.migrate_to).apps
        portfolio = (
            new_apps.get_model("trading212", "Connection").objects.get().portfolio
        )

        self.assertEqual(portfolio.owner_id, user.pk)
        self.assertEqual(portfolio.provider, "trading212")
        self.assertEqual(portfolio.currency_id, euro.pk)
        self.assertEqual(portfolio.total, Decimal("100.50"))
        self.assertEqual(portfolio.cash, Decimal("10"))
        self.assertEqual(portfolio.invested, Decimal("90"))
        self.assertEqual(portfolio.unrealised, Decimal("0.50"))
        self.assertEqual(
            list(Account.objects.filter(portfolio_id=portfolio.pk)), [linked]
        )
        other.refresh_from_db()
        self.assertIsNone(other.portfolio_id)
