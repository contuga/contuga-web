import socket
from unittest import mock

from cryptography.fernet import Fernet
from django.core.checks import Warning
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import SimpleTestCase, override_settings

from contuga import crypto
from contuga.contrib.ai.url_safety import validate_base_url

from .. import checks


class CryptoTests(SimpleTestCase):
    def test_round_trip(self):
        token = crypto.encrypt("secret-key")
        self.assertNotIn("secret-key", token)
        self.assertEqual(crypto.decrypt(token), "secret-key")

    def test_rotation(self):
        old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
        with override_settings(FIELD_ENCRYPTION_KEYS=[old]):
            token = crypto.encrypt("secret-key")
        with override_settings(FIELD_ENCRYPTION_KEYS=[new, old]):
            self.assertEqual(crypto.decrypt(token), "secret-key")
            # New tokens use the first key only.
            new_token = crypto.encrypt("other")
        with override_settings(FIELD_ENCRYPTION_KEYS=[new]):
            self.assertEqual(crypto.decrypt(new_token), "other")

    @override_settings(FIELD_ENCRYPTION_KEYS=[])
    def test_missing_keys(self):
        with self.assertRaises(ImproperlyConfigured):
            crypto.encrypt("x")
        with self.assertRaises(ImproperlyConfigured):
            crypto.decrypt("x")

    @override_settings(FIELD_ENCRYPTION_KEYS=[])
    def test_check_warns_when_keys_missing(self):
        messages = checks.check_encryption_keys(None)
        self.assertEqual(len(messages), 1)
        self.assertIsInstance(messages[0], Warning)

    def test_check_passes_when_keys_present(self):
        self.assertEqual(checks.check_encryption_keys(None), [])


def addrinfo(*addresses):
    return [
        (
            socket.AF_INET6 if ":" in address else socket.AF_INET,
            socket.SOCK_STREAM,
            6,
            "",
            (address, 443),
        )
        for address in addresses
    ]


@override_settings(RECEIPT_ALLOW_PRIVATE_ENDPOINTS=False)
class UrlSafetyTests(SimpleTestCase):
    def assert_rejected(self, url, address):
        with mock.patch("socket.getaddrinfo", return_value=addrinfo(address)):
            with self.assertRaises(ValidationError):
                validate_base_url(url)

    def test_rejects_unsafe_addresses(self):
        for address in (
            "127.0.0.1",
            "::1",
            "169.254.169.254",
            "10.0.0.5",
            "192.168.1.1",
            "::ffff:127.0.0.1",
            "0.0.0.0",  # nosec B104: an address that must be rejected
            "224.0.0.1",
            "fe80::1",
            "100.64.0.1",  # carrier-grade NAT: not "private", not global
            "fc00::1",  # IPv6 unique local
        ):
            with self.subTest(address=address):
                self.assert_rejected("https://example.com/v1", address)

    def test_rejects_literal_ips(self):
        for host in ("127.0.0.1", "[::1]", "169.254.169.254", "[::ffff:127.0.0.1]"):
            with self.subTest(host=host):
                # No mock: IP literals must be rejected even via real getaddrinfo,
                # which does not perform DNS for them.
                with self.assertRaises(ValidationError):
                    validate_base_url(f"https://{host}/v1")

    def test_rejects_if_any_resolved_address_is_private(self):
        with mock.patch(
            "socket.getaddrinfo", return_value=addrinfo("93.184.216.34", "10.0.0.5")
        ):
            with self.assertRaises(ValidationError):
                validate_base_url("https://example.com/v1")

    def test_rejects_http(self):
        with mock.patch("socket.getaddrinfo", return_value=addrinfo("93.184.216.34")):
            with self.assertRaises(ValidationError):
                validate_base_url("http://example.com/v1")

    def test_rejects_other_schemes(self):
        with self.assertRaises(ValidationError):
            validate_base_url("ftp://example.com/v1")

    def test_rejects_unresolvable_host(self):
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror):
            with self.assertRaises(ValidationError):
                validate_base_url("https://nope.invalid/v1")

    def test_rejects_malformed_urls(self):
        for url in ("https://example.com:notaport/v1", "https:///v1", "https://"):
            with self.subTest(url=url):
                with mock.patch("socket.getaddrinfo") as getaddrinfo:
                    with self.assertRaises(ValidationError):
                        validate_base_url(url)
                getaddrinfo.assert_not_called()

    def test_rejects_a_host_that_resolves_to_nothing(self):
        with mock.patch("socket.getaddrinfo", return_value=[]):
            with self.assertRaises(ValidationError):
                validate_base_url("https://example.com/v1")

    def test_rejects_an_unparseable_resolved_address(self):
        with mock.patch("socket.getaddrinfo", return_value=addrinfo("not-an-ip")):
            with self.assertRaises(ValidationError):
                validate_base_url("https://example.com/v1")

    def test_rejects_an_unsafe_address_with_an_ipv6_zone_id(self):
        self.assert_rejected("https://example.com/v1", "fe80::1%eth0")

    def test_allows_public_https(self):
        with mock.patch(
            "socket.getaddrinfo",
            return_value=addrinfo(
                "93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"
            ),
        ):
            validate_base_url("https://example.com/v1")

    @override_settings(RECEIPT_ALLOW_PRIVATE_ENDPOINTS=True)
    def test_allows_private_and_http_when_enabled(self):
        with mock.patch("socket.getaddrinfo", return_value=addrinfo("127.0.0.1")):
            validate_base_url("http://localhost:11434/v1")

    @override_settings(RECEIPT_ALLOW_PRIVATE_ENDPOINTS=True)
    def test_still_rejects_unresolvable_when_enabled(self):
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror):
            with self.assertRaises(ValidationError):
                validate_base_url("http://nope.invalid/v1")
