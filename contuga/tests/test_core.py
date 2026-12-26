from datetime import date
from types import SimpleNamespace

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.paginator import Paginator
from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse
from django.views import generic
from rest_framework import serializers

from contuga.contrib.budgets.models import Budget
from contuga.contrib.currencies.models import ExchangeRate
from contuga.contrib.goals.models import Goal
from contuga.contrib.notifications.models import BUDGET_OVER, Notification
from contuga.contrib.pages.constants import HOME_TYPE
from contuga.contrib.pages.models import Page
from contuga.contrib.receipts.models import AIProviderCredential, MerchantCategoryRule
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

    def test_browserconfig(self):
        response = self.client.get(reverse("browserconfig"))

        self.assertEqual(response["Content-Type"], "text/xml")
        self.assertContains(response, "icons/mstile-150x150")

    def test_language_can_be_switched(self):
        response = self.client.post(
            reverse("set_language"), {"language": "bg", "next": reverse("users:login")}
        )

        self.assertRedirects(
            response, "/bg/users/login/", fetch_redirect_response=False
        )
        self.assertContains(self.client.get(response.url), "Забравена парола")


class AdminTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user(is_staff=True, is_superuser=True)
        self.client.force_login(self.user)
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.category = self.create_category()
        self.transaction = self.create_expenditure()
        self.credential = AIProviderCredential(user=self.user, provider="claude")
        self.credential.set_api_key("sk-abcdef1234")
        self.credential.save()
        MerchantCategoryRule.objects.create(
            user=self.user, merchant="lidl", category=self.category
        )
        Budget.objects.create(
            author=self.user,
            category=self.category,
            currency=self.currency,
            amount=100,
        )
        Goal.objects.create(
            author=self.user, name="Holiday", account=self.account, amount=1000
        )
        ExchangeRate.objects.create(
            author=self.user,
            from_currency=self.currency,
            to_currency=self.create_currency(name="Euro", code="EUR"),
            rate=2,
            date=date(2026, 1, 1),
        )
        Notification.objects.create(user=self.user, kind=BUDGET_OVER, key="key")
        Page.objects.create(
            type=HOME_TYPE, title="Welcome", slug="welcome", background="a.png"
        )

    def models(self):
        for model, model_admin in admin.site._registry.items():
            if model.__module__.startswith("contuga."):
                name = f"admin:{model._meta.app_label}_{model._meta.model_name}"
                yield model, model_admin, name

    def test_lists(self):
        for model, _admin, name in self.models():
            with self.subTest(model=model.__name__):
                response = self.client.get(reverse(f"{name}_changelist"))

                self.assertGreater(response.context["cl"].result_count, 0)

    def test_search(self):
        for model, model_admin, name in self.models():
            with self.subTest(model=model.__name__):
                if model_admin.search_fields:
                    response = self.client.get(
                        reverse(f"{name}_changelist"), {"q": "nothing like this"}
                    )

                    self.assertEqual(response.context["cl"].result_count, 0)

    def test_search_by_author(self):
        for name in ("categories_category", "currencies_currency"):
            with self.subTest(name=name):
                url = reverse(f"admin:{name}_changelist")
                mine = self.client.get(url, {"q": self.user.email}).context["cl"]
                others = self.client.get(url, {"q": "jane@"}).context["cl"]

                self.assertGreater(mine.result_count, 0)
                self.assertEqual(others.result_count, 0)

    def test_change_pages(self):
        for model, _admin, name in self.models():
            with self.subTest(model=model.__name__):
                pk = model.objects.first().pk
                response = self.client.get(reverse(f"{name}_change", args=[pk]))

                self.assertEqual(response.status_code, 200)

    def test_add_pages(self):
        for model, _admin, name in self.models():
            with self.subTest(model=model.__name__):
                response = self.client.get(reverse(f"{name}_add"))

                # Keys are entered in the app, which verifies and encrypts them.
                expected = 403 if model is AIProviderCredential else 200
                self.assertEqual(response.status_code, expected)

    def test_keys_are_masked(self):
        response = self.client.get(
            reverse(
                "admin:receipts_aiprovidercredential_change", args=[self.credential.pk]
            )
        )

        self.assertContains(response, "••••1234")
        self.assertNotContains(response, "sk-abcdef1234")
        self.assertNotContains(response, self.credential.encrypted_api_key)

    def test_add_a_user(self):
        response = self.client.post(
            reverse("admin:users_user_add"),
            {
                "email": "jane@example.com",
                "password1": "Secret123+",
                "password2": "Secret123+",
                "usable_password": "true",
            },
        )

        self.assertEqual(response.status_code, 302)
        user = UserModel.objects.get(email="jane@example.com")
        self.assertTrue(user.check_password("Secret123+"))
        self.assertFalse(user.is_staff)

    def test_only_for_staff(self):
        self.client.force_login(self.create_user(email="jane@example.com"))

        for model, _admin, name in self.models():
            with self.subTest(model=model.__name__):
                response = self.client.get(reverse(f"{name}_changelist"))

                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("admin:login"), response.url)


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
