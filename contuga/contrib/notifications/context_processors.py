from django.utils.functional import SimpleLazyObject


def unread_notifications(request):
    """How many notices the user hasn't seen, for the bell in the navigation.
    Lazy, so pages that don't show it don't query."""
    if not request.user.is_authenticated:
        return {}
    return {
        "unread_notifications": SimpleLazyObject(
            lambda: request.user.notifications.filter(read_at__isnull=True).count()
        )
    }
