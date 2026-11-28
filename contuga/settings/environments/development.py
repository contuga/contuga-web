import os

from .components.base import BASE_DIR

DEBUG = True
ALLOWED_HOSTS = ["*"]
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "pipeline.storage.NonPackagingPipelineStorage",
    },
}
SECRET_KEY = "SECRET_KEY"
RECAPTCHA_PRIVATE_KEY = "RECAPTCHA_PRIVATE_KEY"
RECAPTCHA_PUBLIC_KEY = "RECAPTCHA_PUBLIC_KEY"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.path.join(BASE_DIR, "db.sqlite3"),
    }
}

# Receipt scanning: a fixed development-only key, never use in production.
FIELD_ENCRYPTION_KEYS = ["zmrVwG0w3yAf8V7Yk3zq2rC0-ox_GSo8Z3qkmGJqkN8="]
RECEIPT_ALLOW_PRIVATE_ENDPOINTS = True
