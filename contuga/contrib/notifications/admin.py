from django.contrib import admin

from . import models


@admin.register(models.Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("user", "kind", "key", "created_at", "read_at", "emailed_at")
    list_filter = ("kind",)
