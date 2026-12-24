from django import forms
from django.conf import settings
from django.utils.translation import gettext_lazy as _

from contuga.contrib.ai import constants


class CredentialForm(forms.Form):
    api_key = forms.CharField(
        label=_("API key"),
        required=False,
        strip=True,
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "off"}),
    )
    model = forms.CharField(
        label=_("Model"),
        required=False,
        max_length=128,
        # Filled by the "Load models" button; free text still works.
        widget=forms.TextInput(attrs={"list": "model-options"}),
    )

    def __init__(self, *args, provider, credential=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.provider = provider
        self.credential = credential

        default_model = settings.RECEIPT_DEFAULT_MODELS.get(provider, "")
        if default_model:
            self.fields["model"].widget.attrs["placeholder"] = default_model
            self.fields["model"].help_text = _(
                "Leave empty to use the default model (%(model)s)."
            ) % {"model": default_model}

        if credential is not None and credential.encrypted_api_key:
            self.fields["api_key"].help_text = _(
                "Leave empty to keep the current key (%(masked)s)."
            ) % {"masked": credential.masked_key}

        if provider == constants.OPENAI_COMPATIBLE:
            self.fields["model"].required = True
            self.fields["api_key"].help_text = self.fields["api_key"].help_text or _(
                "Optional. A local server such as Ollama needs no key."
            )
            presets = settings.RECEIPT_OPENAI_COMPATIBLE_PRESETS
            self.fields["preset"] = forms.ChoiceField(
                label=_("Preset"),
                required=False,
                choices=[("", "---------")]
                + [(url, label) for label, url in presets.items()],
            )
            self.fields["base_url"] = forms.URLField(
                label=_("Base URL"),
                required=True,
                max_length=500,
                # Django 6's default. An address typed without a scheme gets
                # https, so an API key isn't sent in the clear by accident.
                assume_scheme="https",
            )
            self.order_fields(["preset", "base_url", "api_key", "model"])

    def clean_model(self):
        # Native providers fall back to the default model when this is blank.
        return self.cleaned_data["model"].strip()
