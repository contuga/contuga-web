from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class ReceiptsConfig(AppConfig):
    name = "contuga.contrib.receipts"
    verbose_name = _("Receipts")

    def ready(self):
        from . import checks  # noqa: F401
        from . import signals  # noqa: F401
