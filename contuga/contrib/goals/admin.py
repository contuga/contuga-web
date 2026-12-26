from django.contrib import admin

from . import models


@admin.register(models.Goal)
class GoalAdmin(admin.ModelAdmin):
    list_filter = ("author", "created_at", "updated_at")
    list_display = ("name", "amount", "account", "date", "author", "created_at")
    list_per_page = 15
    search_fields = ("name", "author__email")
