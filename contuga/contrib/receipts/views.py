import hashlib
import logging

from django.conf import settings as django_settings
from django.contrib import messages
from django.contrib.auth import mixins
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views import generic
from rest_framework import permissions, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from contuga.contrib.ai import constants, exceptions
from contuga.contrib.ai.rate_limit import hit_rate_limit
from contuga.contrib.ai.url_safety import validate_base_url

from . import forms, models, serializers, services
from .extractors import get_extractor_for_credential

logger = logging.getLogger("contuga.receipts")

MODEL_LIST_CACHE_TIMEOUT = 60 * 60
MAX_API_KEY_LENGTH = 1000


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


class ModelListView(mixins.LoginRequiredMixin, ProviderMixin, generic.View):
    """Lists the provider's models for the "Load models" button.

    The key comes from the form, or from the user's own saved credential when
    the field is blank. It never appears in the response, the cache key or logs.
    """

    http_method_names = ["post"]

    STATUS_BY_ERROR = (
        (exceptions.NotConfigured, 400),
        (exceptions.InvalidCredentials, 401),
        (exceptions.RateLimited, 429),
        (exceptions.ExtractionFailed, 502),
    )

    @staticmethod
    def _error(message, status):
        return JsonResponse({"error": str(message)}, status=status)

    def _build_credential(self, provider, api_key, base_url, model):
        credential = models.AIProviderCredential(
            user=self.request.user, provider=provider, model=model, base_url=base_url
        )
        if api_key:
            credential.set_api_key(api_key)
        else:
            # Only the user's own credential, never anyone else's, and only
            # for the URL it was saved with, so a typed URL can't receive it.
            saved = self.get_credential()
            if saved is not None and saved.base_url == base_url:
                credential.encrypted_api_key = saved.encrypted_api_key
        return credential

    @staticmethod
    def _cache_key(user, provider, base_url, api_key):
        digest = hashlib.sha256(api_key.encode()).hexdigest()
        url_digest = hashlib.sha256(base_url.encode()).hexdigest()
        return f"receipts:model-list:{user.pk}:{provider}:{url_digest}:{digest}"

    def post(self, request, *args, **kwargs):
        provider = kwargs["provider"]
        api_key = request.POST.get("api_key", "").strip()
        model = request.POST.get("model", "").strip()
        base_url = ""
        if provider == constants.OPENAI_COMPATIBLE:
            base_url = request.POST.get("base_url", "").strip()

        if len(api_key) > MAX_API_KEY_LENGTH or len(model) > 128:
            return self._error(gettext("The request is invalid."), 400)
        if provider == constants.OPENAI_COMPATIBLE:
            if not base_url:
                return self._error(gettext("Enter the base URL first."), 400)
            try:
                validate_base_url(base_url)
            except ValidationError as e:
                return self._error(" ".join(e.messages), 400)

        if not hit_rate_limit(
            "model-list-rate",
            request.user,
            django_settings.RECEIPT_MODEL_LIST_RATE_LIMIT,
        ):
            return self._error(
                gettext("Too many requests. Try again later."),
                429,
            )

        credential = self._build_credential(provider, api_key, base_url, model)
        # Hash the key actually used, so a saved key and a typed one differ.
        cache_key = self._cache_key(
            request.user, provider, base_url, api_key or credential.encrypted_api_key
        )
        models_list = cache.get(cache_key)

        if models_list is None:
            try:
                extractor = get_extractor_for_credential(credential)
                models_list = extractor.list_models()
            except exceptions.AIError as e:
                for error_class, status in self.STATUS_BY_ERROR:
                    if isinstance(e, error_class):
                        return self._error(e, status)
                return self._error(gettext("The model list could not be loaded."), 502)
            cache.set(cache_key, models_list, MODEL_LIST_CACHE_TIMEOUT)

        return JsonResponse(
            {
                "models": models_list,
                "default": django_settings.RECEIPT_DEFAULT_MODELS.get(provider, ""),
            }
        )


class CredentialTestView(mixins.LoginRequiredMixin, ProviderMixin, generic.View):
    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        credential = self.get_credential()
        if credential is None:
            raise Http404
        try:
            services.reverify_credential(credential)
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        else:
            messages.success(request, _("The API key works."))
        return redirect("settings:detail")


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
        # drf-spectacular introspects views with an anonymous user.
        if getattr(self, "swagger_fake_view", False):
            return models.AIProviderCredential.objects.none()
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
