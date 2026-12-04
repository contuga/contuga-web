from datetime import date, datetime
from datetime import timezone as dt_timezone

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from contuga.contrib.accounts.models import Account
from contuga.contrib.currencies.models import Currency


class BackfillTransactionDateTests(TransactionTestCase):
    migrate_from = [("transactions", "0005_transaction_date")]
    migrate_to = [("transactions", "0006_backfill_transaction_date")]

    def tearDown(self):
        # Later tests share the database, so leave it on the latest schema.
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_date_is_backfilled_in_local_timezone(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        old_apps = executor.loader.project_state(self.migrate_from).apps

        Transaction = old_apps.get_model("transactions", "Transaction")

        # The historical state only contains the migrations that transactions
        # depends on, while the database has every app fully migrated, so the
        # related objects are created with the real models.
        user = get_user_model().objects.create_user(
            email="john.doe@example.com", password="password"
        )
        currency = Currency.objects.create(name="Lev", code="BGN", author=user)
        account = Account.objects.create(name="Acc", currency=currency, owner=user)

        # 23:30 UTC on 14 March is already 15 March in Europe/Sofia (UTC+2)
        late = Transaction.objects.create(
            amount=1, author_id=user.pk, account_id=account.pk
        )
        Transaction.objects.filter(pk=late.pk).update(
            created_at=datetime(2024, 3, 14, 23, 30, tzinfo=dt_timezone.utc)
        )
        early = Transaction.objects.create(
            amount=1, author_id=user.pk, account_id=account.pk
        )
        Transaction.objects.filter(pk=early.pk).update(
            created_at=datetime(2024, 3, 14, 10, 0, tzinfo=dt_timezone.utc)
        )

        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)
        new_apps = executor.loader.project_state(self.migrate_to).apps
        NewTransaction = new_apps.get_model("transactions", "Transaction")

        self.assertEqual(NewTransaction.objects.get(pk=late.pk).date, date(2024, 3, 15))
        self.assertEqual(
            NewTransaction.objects.get(pk=early.pk).date, date(2024, 3, 14)
        )
