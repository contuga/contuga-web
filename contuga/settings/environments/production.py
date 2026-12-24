DEBUG = False
EMAIL_BACKEND = "anymail.backends.mailjet.EmailBackend"
IS_TRACKING_ENABLED = True

# Shared by the workers and kept over restarts, so rate limits hold. The table
# is created by `manage.py createcachetable`.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "django_cache",
        "OPTIONS": {"MAX_ENTRIES": 10_000},
    }
}
