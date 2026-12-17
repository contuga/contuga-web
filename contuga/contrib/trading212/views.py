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
from .client import RateLimited, Trading212Error
from .models import Connection


class ConnectionMixin(mixins.LoginRequiredMixin):
    """The user's connection; without one they're asked for the keys."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.connection = Connection.objects.filter(user=request.user).first()
        if self.connection is None:
            return redirect("trading212:connect")
        return super().dispatch(request, *args, **kwargs)


class DetailView(ConnectionMixin, generic.TemplateView):
    template_name = "trading212/detail.html"

    def get_context_data(self, **kwargs):
        linked = {
            linked.currency_code: linked.account
            for linked in self.connection.linked_accounts.select_related("account")
        }
        return super().get_context_data(
            connection=self.connection,
            drafts=services.drafts(self.connection)
            .select_related("account")
            .order_by("file_name"),
            currencies=[
                {"code": code, "waiting": waiting, "account": linked.get(code)}
                for code, waiting in services.currencies(self.connection).items()
            ],
            **kwargs,
        )


class ConnectView(mixins.LoginRequiredMixin, generic.FormView):
    template_name = "trading212/connect.html"
    form_class = forms.KeysForm
    success_url = reverse_lazy("trading212:detail")

    def form_valid(self, form):
        if not hit_rate_limit(
            "trading212-connect",
            self.request.user,
            settings.TRADING212_CONNECT_RATE_LIMIT,
        ):
            form.add_error(None, _("Too many requests. Try again later."))
            return self.form_invalid(form)
        try:
            services.connect(self.request.user, **form.cleaned_data)
        except Trading212Error as error:
            form.add_error(None, str(error))
            return self.form_invalid(form)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, _("The API key was verified and saved."))
        return super().form_valid(form)


class AccountsView(ConnectionMixin, generic.FormView):
    template_name = "trading212/accounts.html"
    form_class = forms.AccountsForm
    success_url = reverse_lazy("trading212:detail")

    def get_form_kwargs(self):
        return {
            **super().get_form_kwargs(),
            "connection": self.connection,
            "codes": list(services.currencies(self.connection)),
        }

    def form_valid(self, form):
        services.link_accounts(self.connection, form.accounts())
        services.build_drafts(self.connection)
        return super().form_valid(form)


class SyncView(ConnectionMixin, generic.View):
    """Makes one request to Trading 212 at a time; the page calls it until
    it's done. The first call of a sync has start=1."""

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        connection = self.connection
        if "start" in request.POST:
            services.start(connection)
        try:
            wait = services.step(connection)
        except RateLimited as error:
            wait = error.wait
        except Trading212Error as error:
            return JsonResponse({"error": str(error)}, status=502)

        connection.refresh_from_db()
        done = not connection.queue
        if done:
            services.build_drafts(connection)
        return JsonResponse(
            {"done": done, "wait": wait, "count": connection.entries.count()}
        )


class DisconnectView(ConnectionMixin, generic.TemplateView):
    template_name = "trading212/disconnect.html"

    def post(self, request, *args, **kwargs):
        services.disconnect(self.connection)
        messages.success(request, _("Trading 212 was disconnected."))
        return redirect("settings:detail")
