from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

BEFORE = [
    ("categories", "0003_categoryrule"),
    ("receipts", "0002_merchant_category_rule"),
]
AFTER = [("categories", "0004_learned_rules_from_receipts")]


class LearnedRulesMigrationTestCase(TransactionTestCase):
    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        self.migrate(executor_leaf_nodes())

    def test_receipt_merchants_become_learned_rules(self):
        apps = self.migrate(BEFORE)
        User = apps.get_model("users", "User")
        Category = apps.get_model("categories", "Category")
        MerchantCategoryRule = apps.get_model("receipts", "MerchantCategoryRule")
        user = User.objects.create(email="john.doe@example.com", username="john")
        food = Category.objects.create(name="Food", author=user)
        MerchantCategoryRule.objects.create(user=user, merchant="lidl", category=food)

        apps = self.migrate(AFTER)

        CategoryRule = apps.get_model("categories", "CategoryRule")
        rule = CategoryRule.objects.get()
        self.assertEqual(
            (
                rule.author_id,
                rule.pattern,
                rule.match_type,
                rule.transaction_type,
                rule.category_id,
                rule.source,
            ),
            (user.pk, "lidl", "equals", "expenditure", food.pk, "learned"),
        )


def executor_leaf_nodes():
    executor = MigrationExecutor(connection)
    return executor.loader.graph.leaf_nodes()
