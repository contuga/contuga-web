from django.test import TestCase

from ..models import User


class UserManagerTestCase(TestCase):
    def test_an_email_is_required(self):
        with self.assertRaises(ValueError):
            User.objects.create_user(email="", password="password")

    def test_create_superuser(self):
        user = User.objects.create_superuser(
            email="admin@example.com", password="password"
        )

        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.check_password("password"))

    def test_a_superuser_must_be_staff_and_superuser(self):
        for field in ("is_staff", "is_superuser"):
            with self.subTest(field):
                with self.assertRaises(ValueError):
                    User.objects.create_superuser(
                        email="admin@example.com", password="password", **{field: False}
                    )
        self.assertFalse(User.objects.exists())
