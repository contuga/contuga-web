from django.contrib import messages
from django.contrib.auth import mixins
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.views import generic
from rest_framework import permissions, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from . import constants, forms, models, serializers, services


class ProviderMixin:
    """Resolves the provider from the URL and scopes lookups to the user."""

    def dispatch(self, request, *args, **kwargs):
        if kwargs.get("provider") not in constants.PROVIDERS:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_credential(self):
        return models.AIProviderCredential.objects.filter(
            user=self.request.user, provider=self.kwargs["provider"]
        ).first()


class CredentialFormView(mixins.LoginRequiredMixin, ProviderMixin, generic.FormView):
    form_class = forms.CredentialForm
    template_name = "receipts/credential_form.html"
    success_url = reverse_lazy("settings:detail")

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.credential = None

    def dispatch(self, request, *args, **kwargs):
        # The credential lookup needs an authenticated user.
        if (
            request.user.is_authenticated
            and kwargs.get("provider") in constants.PROVIDERS
        ):
            self.credential = self.get_credential()
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["provider"] = self.kwargs["provider"]
        kwargs["credential"] = self.credential
        return kwargs

    def get_initial(self):
        initial = super().get_initial()
        if self.credential is not None:
            initial["model"] = self.credential.model
            initial["base_url"] = self.credential.base_url
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        provider = self.kwargs["provider"]
        context["provider"] = provider
        context["provider_label"] = dict(constants.PROVIDER_CHOICES)[provider]
        context["credential"] = self.credential
        return context

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            services.save_credential(
                user=self.request.user,
                provider=self.kwargs["provider"],
                api_key=data.get("api_key", ""),
                model=data.get("model", ""),
                base_url=data.get("base_url", ""),
                instance=self.credential,
            )
        except ValidationError as e:
            if hasattr(e, "error_dict"):
                for field, errors in e.error_dict.items():
                    form.add_error(field if field in form.fields else None, errors)
            else:
                form.add_error(None, e)
            return self.form_invalid(form)

        messages.success(self.request, _("The API key was verified and saved."))
        return super().form_valid(form)


class CredentialDeleteView(
    mixins.LoginRequiredMixin, ProviderMixin, generic.DeleteView
):
    template_name = "receipts/credential_confirm_delete.html"
    success_url = reverse_lazy("settings:detail")

    def get_object(self, queryset=None):
        return get_object_or_404(
            models.AIProviderCredential,
            user=self.request.user,
            provider=self.kwargs["provider"],
        )

    def form_valid(self, form):
        provider = self.object.provider
        settings = self.request.user.settings
        if settings.receipt_provider == provider:
            settings.receipt_provider = ""
            settings.save(update_fields=["receipt_provider"])
        return super().form_valid(form)


class AIProviderCredentialViewSet(viewsets.ModelViewSet):
    serializer_class = serializers.AIProviderCredentialSerializer
    http_method_names = ("get", "post", "put", "patch", "delete")

    def get_permissions(self):
        permission_classes = super().get_permissions()
        permission_classes.append(permissions.IsAuthenticated())
        return permission_classes

    def get_queryset(self):
        return models.AIProviderCredential.objects.filter(user=self.request.user)

    def perform_destroy(self, instance):
        settings = self.request.user.settings
        if settings.receipt_provider == instance.provider:
            settings.receipt_provider = ""
            settings.save(update_fields=["receipt_provider"])
        instance.delete()

    @action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        credential = self.get_object()
        try:
            services.reverify_credential(credential)
        except ValidationError as e:
            from rest_framework.exceptions import ValidationError as DRFValidationError

            raise DRFValidationError(
                e.message_dict if hasattr(e, "error_dict") else e.messages
            )
        return Response(self.get_serializer(credential).data)
