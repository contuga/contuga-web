import ipaddress
import socket
from urllib.parse import urlparse

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _


def _is_unsafe_address(raw_address):
    # Strip an IPv6 zone id (e.g. "fe80::1%eth0").
    address = ipaddress.ip_address(raw_address.split("%", 1)[0])
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    # `not is_global` also covers ranges that aren't "private" but aren't
    # publicly routable either, such as carrier-grade NAT (100.64.0.0/10).
    return (
        not address.is_global
        or address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    )


def validate_base_url(url):
    """Raise ValidationError if `url` is not safe to send requests to.

    Pure and reusable: it is called when a credential is saved and should be
    called again before every outgoing request (DNS rebinding).
    """
    allow_private = getattr(settings, "RECEIPT_ALLOW_PRIVATE_ENDPOINTS", False)

    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise ValidationError(_("Enter a valid URL."))

    allowed_schemes = ("https", "http") if allow_private else ("https",)
    if parsed.scheme not in allowed_schemes:
        if parsed.scheme == "http":
            raise ValidationError(_("The URL must use https."))
        raise ValidationError(_("Enter a valid URL."))

    if not hostname:
        raise ValidationError(_("Enter a valid URL."))

    try:
        infos = socket.getaddrinfo(
            hostname, port or parsed.scheme, type=socket.SOCK_STREAM
        )
    except (socket.gaierror, UnicodeError, OSError):
        raise ValidationError(_("The host could not be resolved."))

    if not infos:
        raise ValidationError(_("The host could not be resolved."))

    if not allow_private:
        for info in infos:
            try:
                unsafe = _is_unsafe_address(info[4][0])
            except ValueError:
                unsafe = True
            if unsafe:
                raise ValidationError(
                    _("The URL points to a private or reserved network address.")
                )
