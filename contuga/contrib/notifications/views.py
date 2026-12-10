from django.contrib.auth import mixins
from django.utils import timezone
from django.views import generic

from .models import Notification
from .reminders import create_reminders


class NotificationListView(mixins.LoginRequiredMixin, generic.ListView):
    paginate_by = 30

    def get(self, request, *args, **kwargs):
        # Also works without the cron job, which only adds the emails.
        create_reminders(request.user)
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        return Notification.objects.filter(user=self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        notices = list(context["object_list"])
        context["object_list"] = context["notifications"] = notices
        unread = [notice.pk for notice in notices if notice.read_at is None]
        context["unread_ids"] = set(unread)
        # Seen now; the page still highlights them this once.
        Notification.objects.filter(pk__in=unread).update(read_at=timezone.now())
        context["unread_notifications"] = 0
        return context
