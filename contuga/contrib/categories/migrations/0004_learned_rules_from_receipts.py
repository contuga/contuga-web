from django.db import migrations


def copy_merchant_rules(apps, schema_editor):
    """The categories learned from scanned receipts become learned category
    rules. The old table is left in place for now."""
    MerchantCategoryRule = apps.get_model("receipts", "MerchantCategoryRule")
    CategoryRule = apps.get_model("categories", "CategoryRule")

    CategoryRule.objects.bulk_create(
        [
            CategoryRule(
                author_id=rule.user_id,
                pattern=rule.merchant,
                match_type="equals",
                transaction_type="expenditure",
                category_id=rule.category_id,
                source="learned",
            )
            for rule in MerchantCategoryRule.objects.all()
        ],
        ignore_conflicts=True,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("categories", "0003_categoryrule"),
        ("receipts", "0002_merchant_category_rule"),
    ]

    operations = [
        migrations.RunPython(copy_merchant_rules, migrations.RunPython.noop),
    ]
