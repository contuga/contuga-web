import re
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

    def test_registration_with_a_taken_email(self):
        self.create_user()

        response = self.client.post(
            reverse("users:registration"),
            {
                "email": "john.doe@example.com",
                "password1": "Secret123+",
                "password2": "Secret123+",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("email", response.context["form"].errors)
        self.assertEqual(UserModel.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 0)

    def test_registration_when_it_is_closed(self):
        with self.settings(REGISTRATION_OPEN=False):
            response = self.client.get(reverse("users:registration"), follow=True)

        self.assertRedirects(response, reverse("users:registration_disallowed"))
        self.assertContains(response, _("Registration is currently disallowed"))

    def test_activation_with_an_invalid_key(self):
        user = self.create_user(is_active=False)
        key = self.get_activation_key(user) + "x"

        self.assert_not_activated(user, key)

    def test_activation_with_an_expired_key(self):
        user = self.create_user(is_active=False)
        key = self.get_activation_key(user)

        with self.settings(ACCOUNT_ACTIVATION_DAYS=-1):
            self.assert_not_activated(user, key)

    def assert_not_activated(self, user, key):
        response = self.client.post(
            reverse("users:activate", args=[key]), {"activation_key": key}
        )

        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    def test_login_is_refused(self):
        self.create_user()
        self.create_user(email="inactive@example.com", is_active=False)

        for email, password in (
            ("john.doe@example.com", "wrong"),
            ("nobody@example.com", "password"),
            ("inactive@example.com", "password"),
        ):
            with self.subTest(email=email):
                response = self.client.post(
                    reverse("users:login"), {"username": email, "password": password}
                )

                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].non_field_errors())
                self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_does_not_redirect_to_other_sites(self):
        self.create_user()

        response = self.client.post(
            reverse("users:login") + "?next=https://example.org/",
            {"username": "john.doe@example.com", "password": "password"},
        )

        self.assertRedirects(
            response, reverse("dashboard:index"), fetch_redirect_response=False
        )

    def test_logout(self):
        self.client.force_login(self.create_user())
        url = reverse("users:logout")

        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertIn("_auth_user_id", self.client.session)

        response = self.client.post(url)

        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)

    def get_activation_key(self, user):
        REGISTRATION_SALT = getattr(settings, "REGISTRATION_SALT", "registration")
        return signing.dumps(obj=user.get_username(), salt=REGISTRATION_SALT)

    def get_activation_link(self, activation_key, wsgi_request):
        return wsgi_request.build_absolute_uri(
            reverse("users:activate", args=[activation_key])
        )


class PasswordChangeTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.client.force_login(self.user)
        self.url = reverse("users:password_change")

    def change(self, old="password", new="Secret123+", repeated=None):
        return self.client.post(
            self.url,
            {
                "old_password": old,
                "new_password1": new,
                "new_password2": repeated or new,
            },
            follow=True,
        )

    def has_password(self, password):
        self.user.refresh_from_db()
        return self.user.check_password(password)

    def test_form(self):
        response = self.client.get(self.url)

        self.assertTemplateUsed(response, "users/password_change_form.html")

    def test_change(self):
        response = self.change()

        self.assertRedirects(response, reverse("users:password_change_done"))
        self.assertTemplateUsed(response, "users/password_change_done.html")
        self.assertTrue(self.has_password("Secret123+"))
        # Still logged in
        self.assertEqual(response.context["user"], self.user)

    def test_refused(self):
        for field, passwords in (
            ("old_password", {"old": "wrong"}),
            ("new_password2", {"repeated": "Different123+"}),
            ("new_password2", {"new": "12345"}),
        ):
            with self.subTest(**passwords):
                response = self.change(**passwords)

                self.assertIn(field, response.context["form"].errors)
                self.assertTrue(self.has_password("password"))

    def test_login_is_required(self):
        self.client.logout()

        for name in ("password_change", "password_change_done"):
            with self.subTest(name=name):
                response = self.client.get(reverse(f"users:{name}"))

                self.assertEqual(response.status_code, 302)
                self.assertIn("/users/login/", response.url)


class PasswordResetTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()

    def request_reset(self, email="john.doe@example.com"):
        return self.client.post(
            reverse("users:password_reset"), {"email": email}, follow=True
        )

    def get_link(self):
        self.request_reset()
        return re.search(r"http://testserver(\S+)", mail.outbox[-1].body)[1]

    def test_form(self):
        response = self.client.get(reverse("users:password_reset"))

        self.assertTemplateUsed(response, "users/password_reset_form.html")

    def test_sends_a_link(self):
        response = self.request_reset()

        self.assertRedirects(response, reverse("users:password_reset_done"))
        self.assertTemplateUsed(response, "users/password_reset_done.html")
        [message] = mail.outbox
        self.assertEqual(message.to, [self.user.email])
        self.assertIn("/users/reset/", message.body)

    def test_does_not_reveal_who_has_an_account(self):
        self.create_user(email="inactive@example.com", is_active=False)

        for email in ("nobody@example.com", "inactive@example.com"):
            with self.subTest(email=email):
                response = self.request_reset(email)

                self.assertRedirects(response, reverse("users:password_reset_done"))
                self.assertEqual(len(mail.outbox), 0)

    def test_the_link_sets_a_new_password_once(self):
        link = self.get_link()
        form = self.client.get(link, follow=True)
        self.assertTrue(form.context["validlink"])

        response = self.client.post(
            form.request["PATH_INFO"],
            {"new_password1": "Secret123+", "new_password2": "Secret123+"},
            follow=True,
        )

        self.assertRedirects(response, reverse("users:password_reset_complete"))
        self.assertTemplateUsed(response, "users/password_reset_complete.html")
        self.assertTrue(
            self.client.login(username=self.user.email, password="Secret123+")
        )
        self.assertFalse(
            self.client.get(link, follow=True).context["validlink"], "used twice"
        )

    def test_a_weak_password_is_refused(self):
        form = self.client.get(self.get_link(), follow=True)

        response = self.client.post(
            form.request["PATH_INFO"],
            {"new_password1": "12345", "new_password2": "12345"},
        )

        self.assertIn("new_password2", response.context["form"].errors)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("password"))

    def test_an_invalid_link(self):
        response = self.client.get(
            reverse("users:password_reset_confirm", args=["MQ", "wrong-token"])
        )

        self.assertFalse(response.context["validlink"])
        self.assertContains(response, "password reset link was invalid")
