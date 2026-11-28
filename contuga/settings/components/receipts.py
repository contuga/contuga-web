"""Settings for receipt scanning (AI-assisted transaction entry)."""

import os
from os import environ

from contuga.settings.components.base import BASE_DIR

# Comma-separated Fernet keys. The first one encrypts, all of them decrypt,
# which allows rotating keys without re-encrypting everything at once.
# Generate one with:
#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
FIELD_ENCRYPTION_KEYS = [
    key.strip()
    for key in environ.get("FIELD_ENCRYPTION_KEYS", "").split(",")
    if key.strip()
]

# Receipt images are stored outside MEDIA_ROOT because nginx serves MEDIA_ROOT
# publicly. They are served only through an ownership-checked Django view.
PRIVATE_MEDIA_ROOT = environ.get(
    "PRIVATE_MEDIA_ROOT", os.path.join(BASE_DIR, "private_media")
)

RECEIPT_MAX_UPLOAD_MB = 10

# (max requests, window in seconds) per user for the parse endpoint.
RECEIPT_RATE_LIMIT = (30, 3600)

# Default model per native provider. The OpenAI-compatible provider has no
# default; the user must enter a model. Verify IDs against current docs.
RECEIPT_DEFAULT_MODELS = {
    "claude": "claude-haiku-5-5",
    "gemini": "",  # Filled in during Phase 2 after checking the Gemini docs.
}

# Allow OpenAI-compatible base URLs that resolve to private, loopback or
# link-local addresses (e.g. a local Ollama). Keep False on shared instances
# to prevent server-side request forgery.
RECEIPT_ALLOW_PRIVATE_ENDPOINTS = False

# Presets offered in the settings form for the OpenAI-compatible provider.
# Label -> base URL. These come from memory and could not be checked against
# each provider's docs from this environment; verify them before release.
RECEIPT_OPENAI_COMPATIBLE_PRESETS = {
    "OpenAI": "https://api.openai.com/v1",
    "OpenRouter": "https://openrouter.ai/api/v1",
    "Mistral": "https://api.mistral.ai/v1",
    "Groq": "https://api.groq.com/openai/v1",
    "Ollama (local)": "http://localhost:11434/v1",
}

# Set to "fake" to force the deterministic FakeExtractor (tests, local dev).
RECEIPT_EXTRACTOR_OVERRIDE = None
