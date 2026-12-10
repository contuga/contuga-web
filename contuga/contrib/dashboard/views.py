from django.contrib.auth import mixins
from django.views.generic.base import TemplateView

from contuga.contrib.analytics.views import overview_cards

from .summary import build_summary


class DashboardView(mixins.LoginRequiredMixin, TemplateView):
    template_name = "dashboard/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        summary = build_summary(self.request.user)
        month = summary["month"]

        context.update(summary)
        context["month_cards"] = [overview_cards(item) for item in month["currencies"]]
        if month["converted"]:
            context["converted_month_cards"] = overview_cards(month["converted"])
        return context
