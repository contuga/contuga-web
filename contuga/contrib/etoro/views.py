from django.conf import settings
from django.contrib import messages
from django.contrib.auth import mixins
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils.translation import gettext as _
from django.views import generic

from contuga.contrib.receipts.rate_limit import hit_rate_limit

from . import forms, services
from .client import EtoroError, RateLimited
from .models import Connection


class ConnectionMixin(mixins.LoginRequiredMixin):
    """The user's connection; without one they're asked for the keys."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.connection = (
            Connection.objects.filter(user=request.user)
            .select_related("portfolio")
            .first()
        )
        if self.connection is None:
            return redirect("etoro:connect")
        return super().dispatch(request, *args, **kwargs)


class DetailView(ConnectionMixin, generic.TemplateView):
    template_name = "etoro/detail.html"

    def get_context_data(self, **kwargs):
        portfolio = self.connection.portfolio
        return super().get_context_data(
            connection=self.connection,
            portfolio=portfolio,
            account=portfolio.accounts.first(),
            waiting=portfolio.trades.filter(booked=False).count()
            + portfolio.payments.filter(booked=False).count(),
            **kwargs,
        )


class ConnectView(mixins.LoginRequiredMixin, generic.FormView):
    template_name = "etoro/connect.html"
    form_class = forms.KeysForm
    success_url = reverse_lazy("etoro:detail")

    def form_valid(self, form):
        if not hit_rate_limit(
            "etoro-connect", self.request.user, settings.ETORO_CONNECT_RATE_LIMIT
        ):
            form.add_error(None, _("Too many requests. Try again later."))
            return self.form_invalid(form)
        try:
            services.connect(self.request.user, **form.cleaned_data)
        except EtoroError as error:
            form.add_error(None, str(error))
            return self.form_invalid(form)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, _("The keys were verified and saved."))
        return super().form_valid(form)


class AccountView(ConnectionMixin, generic.FormView):
    template_name = "etoro/account.html"
    form_class = forms.AccountForm
    success_url = reverse_lazy("etoro:detail")

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "connection": self.connection}

    def form_valid(self, form):
        services.link_account(self.connection, form.cleaned_data["account"])
        services.finish(self.connection)
        return super().form_valid(form)


class SyncView(ConnectionMixin, generic.View):
    """Makes one request to eToro at a time; the page calls it until it's
    done. The first call of a sync has start=1."""

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        connection = self.connection
        if "start" in request.POST:
            services.start(connection)
        try:
            wait = services.step(connection)
        except RateLimited as error:
            wait = error.wait
        except EtoroError as error:
            return JsonResponse({"error": str(error)}, status=502)

        connection.refresh_from_db()
        done = not connection.queue
        if done:
            services.finish(connection)
        return JsonResponse(
            {
                "done": done,
                "wait": wait,
                "count": connection.portfolio.trades.count(),
            }
        )


class DisconnectView(ConnectionMixin, generic.TemplateView):
    template_name = "etoro/disconnect.html"

    def post(self, request, *args, **kwargs):
        services.disconnect(self.connection)
        messages.success(request, _("eToro was disconnected."))
        return redirect("settings:detail")
