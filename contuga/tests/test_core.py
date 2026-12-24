from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.paginator import Paginator
from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse
from django.views import generic
from rest_framework import serializers

from contuga.mixins import SettingsMixin, TestMixin
from contuga.serializers import OwnedRelationsMixin
from contuga.templatetags.paginator import paginate
from contuga.templatetags.urls import get_query_parameters

UserModel = get_user_model()


class PaginateTestCase(SimpleTestCase):
    def pages(self, count, current, **kwargs):
        paginator = Paginator(range(count), 1)
        return list(paginate(paginator, current, **kwargs))

    def test_few_pages_are_all_listed(self):
        self.assertEqual(self.pages(4, 2), [1, 2, 3, 4])

    def test_window_surrounds_the_current_page(self):
        self.assertEqual(self.pages(20, 10), [8, 9, 10, 11, 12])

    def test_window_keeps_its_size_at_the_start(self):
        self.assertEqual(self.pages(20, 1), [1, 2, 3, 4, 5])

    def test_window_keeps_its_size_at_the_end(self):
        self.assertEqual(self.pages(20, 20), [16, 17, 18, 19, 20])

    def test_neighbors_widen_the_window(self):
        self.assertEqual(self.pages(20, 10, neighbors=1), [9, 10, 11])


class QueryParametersTestCase(SimpleTestCase):
    def test_keeps_existing_parameters_and_overrides_given_ones(self):
        request = RequestFactory().get("/", {"page": "3", "type": "income"})

        query = get_query_parameters({"request": request}, page=1, sort="date")

        self.assertEqual(
            sorted(query.split("&")), ["page=1", "sort=date", "type=income"]
        )


class ShowTransferTransactionTestCase(TestCase, TestMixin):
    def test_links_to_the_transaction(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account()
        transaction = self.create_expenditure(amount=12)

        html = Template(
            "{% load transactions %}{% show_transfer_transaction transaction %}"
        ).render(Context({"transaction": transaction}))

        self.assertIn(transaction.get_absolute_url(), html)
        self.assertIn("12.00", html)


class StaticViewsTestCase(SimpleTestCase):
    def test_manifest(self):
        response = self.client.get(reverse("manifest"))

        manifest = response.json()
        self.assertEqual(manifest["name"], "Contuga")
        self.assertEqual(manifest["start_url"], "/")
        self.assertIn("512x512", [icon["sizes"] for icon in manifest["icons"]])

    def test_sitemap(self):
        response = self.client.get(reverse("sitemap"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/xml")


class SettingsMixinTestCase(TestCase, TestMixin):
    class View(SettingsMixin, generic.View):
        pass

    def settings_for(self, user):
        request = RequestFactory().get("/")
        request.user = user
        view = self.View()
        view.setup(request)
        return view.settings

    def test_anonymous_users_have_no_settings(self):
        self.assertIsNone(self.settings_for(AnonymousUser()))

    def test_user_gets_their_own_settings(self):
        user = self.create_user()

        self.assertEqual(self.settings_for(user).user, user)


class OwnedRelationsMixinTestCase(TestCase, TestMixin):
    class Serializer(OwnedRelationsMixin, serializers.Serializer):
        user = serializers.PrimaryKeyRelatedField(queryset=UserModel.objects.all())

    def test_relations_to_models_without_an_owner_are_left_unfiltered(self):
        me = self.create_user()
        other = self.create_user(email="richard.roe@example.com")
        request = SimpleNamespace(user=me)

        serializer = self.Serializer(
            data={"user": other.pk}, context={"request": request}
        )

        self.assertTrue(serializer.is_valid(), serializer.errors)
