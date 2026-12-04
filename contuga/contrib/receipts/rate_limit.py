from django.core.cache import cache


def hit_rate_limit(scope, user, limit_and_window):
    """Count one request and return True while the user is within the limit.

    The counter lives in Django's cache, one per user and scope.
    """
    limit, window = limit_and_window
    key = f"receipts:{scope}:{user.pk}"
    cache.add(key, 0, window)
    try:
        return cache.incr(key) <= limit
    except ValueError:  # Expired between add() and incr().
        cache.set(key, 1, window)
        return True
