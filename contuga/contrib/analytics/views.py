from django.contrib.auth import mixins
from django.views.generic.base import TemplateView
from rest_framework import permissions, status, viewsets
from rest_framework.response import Response

from contuga.contrib.pages import constants as page_constants
from contuga.contrib.pages.models import Page

from . import constants, utils
from .api_filters import ReportsFilterBackend
from .forms import ReportsFilterForm
from .serializers import ReportsListSerializer


def generate_filtered_reports(user, form):
    category = form.cleaned_data.get("category")

    return utils.generate_reports(
        user=user,
        report_unit=form.cleaned_data.get("report_unit"),
        start_date=form.cleaned_data.get("start_date"),
        end_date=form.cleaned_data.get("end_date"),
        grouping=constants.CATEGORIES if category else constants.ACCOUNTS,
        category=category,
    )


class AnalyticsView(mixins.LoginRequiredMixin, TemplateView):
    template_name = "analytics/analytics.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        user = self.request.user

        if self.request.GET:
            form_data = self.request.GET.copy()
            # The select has no blank choice, so show the default when it's missing.
            form_data["report_unit"] = form_data.get("report_unit") or constants.MONTHS
            form = ReportsFilterForm(user, form_data)
        else:
            form = ReportsFilterForm(user)

        if form.is_valid():
            reports = generate_filtered_reports(user, form)
        else:
            reports = utils.generate_reports(user=user)

        if reports:
            context["reports"] = reports

        context["form"] = form
        context["page"] = Page.objects.filter(
            type=page_constants.ANALYTICS_TYPE
        ).first()

        return context


class AnalyticsViewSet(viewsets.ViewSet):
    serializer_class = ReportsListSerializer
    filter_backends = (ReportsFilterBackend,)
    permission_classes = (permissions.IsAuthenticated,)

    def list(self, request):
        user = request.user

        if request.query_params:
            form = ReportsFilterForm(user, request.query_params)

            if not form.is_valid():
                return Response(form.errors, status=status.HTTP_400_BAD_REQUEST)

            reports = generate_filtered_reports(user, form)
        else:
            reports = utils.generate_reports(user=user)

        serializer = ReportsListSerializer(
            instance={
                "count": len(reports),
                "next": None,
                "previous": None,
                "results": reports,
            },
            context={"request": request},
        )

        return Response(serializer.data)
