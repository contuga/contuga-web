from django.contrib import admin

from . import models


@admin.register(models.Budget)
class BudgetAdmin(admin.ModelAdmin):
    list_filter = ("author", "created_at", "updated_at")
    list_display = ("category", "currency", "amount", "author", "created_at")
    list_per_page = 15
    search_fields = ("category__name", "author__email")
