from django.contrib.auth import mixins
from django.http import Http404
from django.utils import timezone
from django.views import generic

from contuga.contrib.settings.models import Settings

from .emails import user_from_unsubscribe_token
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


class UnsubscribeView(generic.TemplateView):
    """Turns email reminders off from the link in an email, without logging
    in. Opening the link only asks to confirm: mail scanners open links."""

    template_name = "notifications/unsubscribe.html"

    def dispatch(self, request, token):
        pk = user_from_unsubscribe_token(token)
        self.user_settings = (
            Settings.objects.filter(user__pk=pk).first() if pk else None
        )
        if self.user_settings is None:
            raise Http404
        return super().dispatch(request, token)

    def post(self, request, token):
        self.user_settings.email_reminders = False
        self.user_settings.save(update_fields=["email_reminders"])
        return self.render_to_response(self.get_context_data(unsubscribed=True))
