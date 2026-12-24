from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


class ManualPaymentsMigrationTests(TransactionTestCase):
    migrate_from = [("investments", "0002_payment_booking")]
    migrate_to = [("investments", "0003_keep_earlier_manual_payments_unbooked")]

    def tearDown(self):
        # Later tests share the database, so leave it on the latest schema.
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_earlier_manual_payments_are_never_booked(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_from)
        apps = executor.loader.project_state(self.migrate_from).apps
        Portfolio = apps.get_model("investments", "Portfolio")
        Payment = apps.get_model("investments", "Payment")
        user = get_user_model().objects.create_user(
            email="john.doe@example.com", password="password"
        )
        payments = {}
        for provider in ("manual", "etoro"):
            portfolio = Portfolio.objects.create(
                owner_id=user.pk, name=provider, provider=provider
            )
            payments[provider] = Payment.objects.create(
                portfolio=portfolio,
                kind="interest",
                amount=5,
                currency_code="EUR",
                paid_at=timezone.now(),
            )

        executor = MigrationExecutor(connection)
        executor.migrate(self.migrate_to)
        apps = executor.loader.project_state(self.migrate_to).apps
        Payment = apps.get_model("investments", "Payment")

        self.assertTrue(Payment.objects.get(pk=payments["manual"].pk).booked)
        self.assertFalse(Payment.objects.get(pk=payments["etoro"].pk).booked)
        self.assertIsNone(Payment.objects.get(pk=payments["manual"].pk).transaction)
