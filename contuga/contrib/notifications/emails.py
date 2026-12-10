from django.conf import settings
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone, translation

UNSUBSCRIBE_SALT = "notifications.unsubscribe"


def unsubscribe_token(user):
    return signing.dumps(user.pk, salt=UNSUBSCRIBE_SALT)


def user_from_unsubscribe_token(token):
    """The user's pk, or None for a token that wasn't signed here."""
    try:
        return signing.loads(token, salt=UNSUBSCRIBE_SALT)
    except signing.BadSignature:
        return None


def absolute(path):
    return f"{settings.SITE_URL.rstrip('/')}{path}"


def send_digest(user, notices):
    """One email with all of a user's new notices, in their email language.
    Marks them as emailed."""
    with translation.override(user.settings.language):
        context = {
            "user": user,
            "notices": [
                {
                    "title": notice.title(),
                    "message": notice.message(),
                    "url": absolute(notice.get_absolute_url()),
                }
                for notice in notices
            ],
            "notifications_url": absolute(reverse("notifications:list")),
            "unsubscribe_url": absolute(
                reverse("notifications:unsubscribe", args=[unsubscribe_token(user)])
            ),
        }
        subject = render_to_string("notifications/email/subject.txt", context).strip()
        message = EmailMultiAlternatives(
            subject=subject,
            body=render_to_string("notifications/email/body.txt", context),
            to=[user.email],
            headers={"List-Unsubscribe": f"<{context['unsubscribe_url']}>"},
        )
        message.attach_alternative(
            render_to_string("notifications/email/body.html", context), "text/html"
        )

    message.send()
    type(notices[0]).objects.filter(pk__in=[notice.pk for notice in notices]).update(
        emailed_at=timezone.now()
    )
