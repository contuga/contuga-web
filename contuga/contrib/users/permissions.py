from django.conf import settings
from django.utils.translation import gettext_lazy as _
from rest_framework import permissions


class IsHimself(permissions.BasePermission):
    """
    Allow users to access only their own objects
    """

    def has_object_permission(self, request, view, obj):
        return obj == request.user


class IsNotAuthenticated(permissions.BasePermission):
    """
    Allows access only to unauthenticated users.
    """

    def has_permission(self, request, view):
        return not request.user.is_authenticated


class IsRegistrationOpen(permissions.BasePermission):
    """
    Allows access only while new users can register.
    """

    message = _("Registration is currently disallowed")

    def has_permission(self, request, view):
        return getattr(settings, "REGISTRATION_OPEN", True)
