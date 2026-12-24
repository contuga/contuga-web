from django.contrib import admin

from . import models


@admin.register(models.Currency)
class CurrencyAdmin(admin.ModelAdmin):
    list_filter = ("name", "nominal", "author", "created_at", "updated_at")
    list_display = ("name", "nominal", "author", "created_at", "updated_at")
    list_per_page = 15
    search_fields = ("name", "author__email")


@admin.register(models.ExchangeRate)
class ExchangeRateAdmin(admin.ModelAdmin):
    list_filter = ("author", "date")
    list_display = ("from_currency", "to_currency", "rate", "date", "author")
    list_per_page = 15
