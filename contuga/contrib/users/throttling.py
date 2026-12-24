from django.conf import settings
from rest_framework.throttling import BaseThrottle

from contuga.contrib.ai.rate_limit import hit_limit


class RegistrationThrottle(BaseThrottle):
    def allow_request(self, request, view):
        return hit_limit(
            f"register:{self.get_ident(request)}", settings.REGISTRATION_RATE_LIMIT
        )
