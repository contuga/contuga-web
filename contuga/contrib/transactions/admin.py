from django.contrib import admin
from django.utils.translation import gettext_lazy as _

from . import models


@admin.register(models.Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_filter = ("author", "date", "created_at", "updated_at")
    list_display = (
        "amount",
        "author",
        "date",
        "created_at",
        "updated_at",
        "has_receipt",
    )
    readonly_fields = ("has_receipt",)
    exclude = ("receipt",)
    list_per_page = 15
    search_fields = ("amount", "author__email")

    @admin.display(boolean=True, description=_("Receipt"))
    def has_receipt(self, obj):
        return bool(obj.receipt)
