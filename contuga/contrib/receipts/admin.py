from django.contrib import admin
from django.db.models import URLField

from . import models


@admin.register(models.AIProviderCredential)
class AIProviderCredentialAdmin(admin.ModelAdmin):
    list_display = ("user", "provider", "model", "masked_key", "last_verified_at")
    list_filter = ("provider",)
    search_fields = ("user__email",)
    fields = (
        "user",
        "provider",
        "masked_key",
        "model",
        "base_url",
        "last_verified_at",
        "created_at",
        "updated_at",
    )
    formfield_overrides = {URLField: {"assume_scheme": "https"}}
    readonly_fields = ("masked_key", "last_verified_at", "created_at", "updated_at")

    def has_add_permission(self, request):
        # Keys must be entered through the app so they get verified and encrypted.
        return False


@admin.register(models.MerchantCategoryRule)
class MerchantCategoryRuleAdmin(admin.ModelAdmin):
    list_display = ("merchant", "category", "user", "updated_at")
    search_fields = ("merchant", "user__email")
    raw_id_fields = ("user", "category")
