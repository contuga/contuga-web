from django.core.cache import cache


def hit_rate_limit(scope, user, limit_and_window):
    """Count one request and return True while the user is within the limit."""
    return hit_limit(f"{scope}:{user.pk}", limit_and_window)


def hit_limit(key, limit_and_window):
    """Count one request and return True while the key is within the limit.

    Each request takes one of `limit` slots in Django's cache, free again after
    the window. add() is atomic on every backend; incr() isn't on the database
    cache, where it also resets the expiry.
    """
    limit, window = limit_and_window
    return any(
        cache.add(f"receipts:{key}:{slot}", True, window) for slot in range(limit)
    )
