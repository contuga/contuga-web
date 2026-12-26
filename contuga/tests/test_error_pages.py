from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase
from django.views import defaults

from contuga.mixins import TestMixin


class ErrorPagesTestCase(TestCase, TestMixin):
    def test_not_found(self):
        response = self.client.get("/en/no-such-page/")

        self.assertContains(response, "Page not found", status_code=404)

    def test_not_found_when_signed_in(self):
        self.client.force_login(self.create_user())

        response = self.client.get("/en/no-such-page/")

        self.assertContains(response, 'id="sidebar"', status_code=404)

    def test_no_access(self):
        request = RequestFactory().get("/en/")
        request.user = AnonymousUser()
        response = defaults.permission_denied(request, PermissionDenied())

        self.assertContains(response, "No access", status_code=403)

    def test_server_error(self):
        response = defaults.server_error(RequestFactory().get("/en/"))

        self.assertContains(response, "Something went wrong", status_code=500)
