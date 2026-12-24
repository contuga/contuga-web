from django.db import migrations, models


class Migration(migrations.Migration):
    # Not a rename: agreeing to send totals for a summary isn't agreeing to
    # send the names of tags and accounts, so everyone chooses again.
    dependencies = [("settings", "0008_analytics_summary")]

    operations = [
        migrations.RemoveField(model_name="settings", name="analytics_summary"),
        migrations.AddField(
            model_name="settings",
            name="analytics_ai",
            field=models.BooleanField(
                default=False,
                help_text="Ask questions about your statistics and get charts, or have a period described in words. Your AI provider is then sent your questions, the names of your categories, tags and accounts, and totals. It is never sent single transactions or balances.",
                verbose_name="AI in statistics",
            ),
        ),
    ]
