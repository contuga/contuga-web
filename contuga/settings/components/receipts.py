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

# Receipt kinds accepted for scanning and storage, detected from the content:
# "image" (photos and screenshots), "pdf" and "text" (plain-text files).
RECEIPT_ALLOWED_TYPES = {"image", "pdf", "text"}

# PDFs with more pages are rejected. Text files are limited separately and
# much more strictly than RECEIPT_MAX_UPLOAD_MB.
RECEIPT_MAX_PDF_PAGES = 5
RECEIPT_MAX_TEXT_KB = 100

# (max requests, window in seconds) per user for the parse endpoint.
RECEIPT_RATE_LIMIT = (30, 3600)

# (max requests, window in seconds) per user for the "Load models" button.
RECEIPT_MODEL_LIST_RATE_LIMIT = (20, 3600)

# Default model per native provider, used when the user leaves the model
# blank. The OpenAI-compatible provider has no default; the user must enter a
# model. Checked 2026-11-28:
# - claude-haiku-5-5: the cheapest current vision model (Claude API docs and
#   the `anthropic` SDK's model list).
# - gemini-3.5-flash-lite: stable, accepts images, supports structured output,
#   and is the target Google routes the deprecated gemini-2.5-flash to
#   (aistudio.google.com/docs/models). gemini-3.1-flash-lite is slightly
#   cheaper but a generation older.
RECEIPT_DEFAULT_MODELS = {
    "claude": "claude-haiku-5-5",
    "gemini": "gemini-3.5-flash-lite",
}

# Allow OpenAI-compatible base URLs that resolve to private, loopback or
# link-local addresses (e.g. a local Ollama). Keep False on shared instances
# to prevent server-side request forgery.
RECEIPT_ALLOW_PRIVATE_ENDPOINTS = False

# Presets offered in the settings form for the OpenAI-compatible provider.
# Label -> base URL. Checked against each provider's docs on 2026-11-28.
RECEIPT_OPENAI_COMPATIBLE_PRESETS = {
    "OpenAI": "https://api.openai.com/v1",
    "OpenRouter": "https://openrouter.ai/api/v1",
    "Mistral": "https://api.mistral.ai/v1",
    "Groq": "https://api.groq.com/openai/v1",
    "Ollama (local)": "http://localhost:11434/v1",
}

# Set to "fake" to force the deterministic FakeExtractor (tests, local dev).
RECEIPT_EXTRACTOR_OVERRIDE = None
