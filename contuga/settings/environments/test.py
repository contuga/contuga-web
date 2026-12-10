import os
import warnings

from django.utils.deprecation import (
    RemovedInDjango60Warning,
    RemovedInDjango61Warning,
)

from contuga.settings.components.base import BASE_DIR

SKIP_CAPTCHA = True
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

SECRET_KEY = "SECRET_KEY"
RECAPTCHA_PRIVATE_KEY = "RECAPTCHA_PRIVATE_KEY"
RECAPTCHA_PUBLIC_KEY = "RECAPTCHA_PUBLIC_KEY"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.path.join(BASE_DIR, "db.sqlite3"),
    }
}

# Receipt scanning
FIELD_ENCRYPTION_KEYS = ["zmrVwG0w3yAf8V7Yk3zq2rC0-ox_GSo8Z3qkmGJqkN8="]
RECEIPT_EXTRACTOR_OVERRIDE = "fake"
PRIVATE_MEDIA_ROOT = os.path.join(BASE_DIR, "private_media_test")

# The default PBKDF2 hasher takes about a second per password, and most tests
# create users. Tests don't need slow hashes; never use this outside them.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Fail the tests on anything Django will remove, so upgrading stays easy.
warnings.filterwarnings("error", category=RemovedInDjango60Warning)
warnings.filterwarnings("error", category=RemovedInDjango61Warning)
