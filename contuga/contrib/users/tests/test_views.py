from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail, signing
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from contuga.mixins import TestMixin

UserModel = get_user_model()


class UsersTestCase(TestCase, TestMixin):
    def test_registration_get(self):
        url = reverse("users:registration")
        response = self.client.get(url, follow=True)

        self.assertEqual(response.status_code, 200)

    # The activation key is signed with the current second. Pin it, or the key
    # signed for the email and the one rebuilt here can be a second apart.
    @mock.patch("django.core.signing.TimestampSigner.timestamp", return_value="1xbjMx")
    def test_registration(self, timestamp):
        data = {
            "email": "john.doe@example.com",
            "password1": "Secret123+",
            "password2": "Secret123+",
        }
        old_user_count = UserModel.objects.count()

        self.assertEqual(len(mail.outbox), 0)

        url = reverse("users:registration")
        response = self.client.post(url, data=data, follow=True)

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)
        # Assert new user is created
        new_user_count = UserModel.objects.count()
        self.assertEqual(new_user_count, old_user_count + 1)

        # Assert user is saved correctly
        user = UserModel.objects.order_by("date_joined").last()
        self.assertEqual(user.email, data["email"])

        # Assert success message is showed
        success_text = _(
            "Your registration is successful. An activation link has been sent to your email."
        )
        self.assertContains(response=response, text=success_text)

        self.assertEqual(len(mail.outbox), 1)

        activation_key = self.get_activation_key(user)
        activation_link = self.get_activation_link(
            activation_key, response.wsgi_request
        )
        message = mail.outbox[0]

        self.assertIn(activation_link, message.body)

    def test_activation(self):
        user = self.create_user(is_active=False)
        activation_key = self.get_activation_key(user)
        url = reverse("users:activate", args=[activation_key])

        self.assertFalse(user.is_active)

        # Opening the link only shows the confirmation form
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(UserModel.objects.get(pk=user.pk).is_active)

        response = self.client.post(
            url, data={"activation_key": activation_key}, follow=True
        )

        self.assertEqual(response.status_code, 200)

        activated_user = UserModel.objects.get(pk=user.pk)
        self.assertTrue(activated_user.is_active)

        success_text = _("Your activation was successful")
        self.assertContains(response=response, text=success_text)

    def test_registration_redirects_authenticated_users(self):
        self.client.force_login(self.create_user())

        response = self.client.get(reverse("users:registration"))

        self.assertRedirects(
            response, reverse("dashboard:index"), fetch_redirect_response=False
        )

    def test_registration_detects_a_redirect_loop(self):
        self.client.force_login(self.create_user())
        path = reverse("users:registration")

        with self.settings(LOGIN_REDIRECT_URL=path):
            with self.assertRaises(ValueError):
                self.client.get(path)

    def test_profile_is_the_users_own(self):
        user = self.create_user()
        other = self.create_user(email="richard.roe@example.com")
        self.client.force_login(user)

        own = self.client.get(reverse("users:profile", args=[user.uuid]))
        theirs = self.client.get(reverse("users:profile", args=[other.uuid]))

        self.assertEqual(own.status_code, 200)
        self.assertEqual(theirs.status_code, 404)

    def test_login(self):
        data = {"username": "john.doe@example.com", "password": "Secret123+"}

        self.create_user(email=data["username"], password=data["password"])

        url = reverse("users:login")
        response = self.client.post(url, data=data, follow=True)

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert user is authenticated
        user = response.context["user"]
        self.assertTrue(user.is_authenticated)

        self.assertAlmostEqual(
            user.last_login, timezone.now(), delta=timezone.timedelta(seconds=1)
        )

        # Assert user is redirected to the dashboard
        self.assertRedirects(
            response,
            reverse("dashboard:index"),
            status_code=302,
            target_status_code=200,
            fetch_redirect_response=True,
        )

    def get_activation_key(self, user):
        REGISTRATION_SALT = getattr(settings, "REGISTRATION_SALT", "registration")
        return signing.dumps(obj=user.get_username(), salt=REGISTRATION_SALT)

    def get_activation_link(self, activation_key, wsgi_request):
        return wsgi_request.build_absolute_uri(
            reverse("users:activate", args=[activation_key])
        )
