from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from contuga.contrib.categories import constants as category_constants
from contuga.mixins import TestMixin

from ..models import Settings


class SettingsViewTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.settings = Settings.objects.last()
        self.client.force_login(self.user)

        self.currency = self.create_currency()
        self.account = self.create_account()

    def test_update_get(self):
        incomes_category = self.create_category(
            transaction_type=category_constants.INCOME
        )
        expenditures_category = self.create_category(
            transaction_type=category_constants.EXPENDITURE
        )

        self.settings.default_incomes_category = incomes_category
        self.settings.default_expenditures_category = expenditures_category
        self.settings.default_account = self.account
        self.settings.save()

        url = reverse("settings:update")
        response = self.client.get(url)

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        # Assert instance is correct
        instance = response.context.get("object")
        self.assertEqual(instance, self.settings)

        # Assert initial form data is correct
        form = response.context.get("form")
        form_data = {
            "default_incomes_category": form.initial["default_incomes_category"],
            "default_expenditures_category": form.initial[
                "default_expenditures_category"
            ],
            "default_account": form.initial["default_account"],
            "transactions_per_page": form.initial["transactions_per_page"],
        }
        expected_data = {
            "default_incomes_category": self.settings.default_incomes_category.pk,
            "default_expenditures_category": self.settings.default_expenditures_category.pk,
            "default_account": self.settings.default_account.pk,
            "transactions_per_page": self.settings.transactions_per_page,
        }
        self.assertDictEqual(form_data, expected_data)

    def test_update(self):
        incomes_category = self.create_category(
            transaction_type=category_constants.INCOME
        )
        expenditures_category = self.create_category(
            transaction_type=category_constants.EXPENDITURE
        )

        transactions_per_page = self.settings.transactions_per_page = 10

        data = {
            "default_incomes_category": incomes_category.pk,
            "default_expenditures_category": expenditures_category.pk,
            "default_account": self.account.pk,
            "transactions_per_page": transactions_per_page,
            "language": "en",
        }

        url = reverse("settings:update")
        response = self.client.post(url, data=data, follow=True)

        # Assert user is redirected to detail view
        self.assertRedirects(
            response,
            reverse("settings:detail"),
            status_code=302,
            target_status_code=200,
            fetch_redirect_response=True,
        )

        # Assert settings are updated
        updated_settings = Settings.objects.get(pk=self.settings.pk)
        settings_data = {
            "pk": updated_settings.pk,
            "default_incomes_category": updated_settings.default_incomes_category,
            "default_expenditures_category": updated_settings.default_expenditures_category,
            "default_account": updated_settings.default_account,
            "transactions_per_page": updated_settings.transactions_per_page,
        }
        expected_data = {
            "pk": self.user.pk,
            "default_incomes_category": incomes_category,
            "default_expenditures_category": expenditures_category,
            "default_account": self.account,
            "transactions_per_page": transactions_per_page,
        }
        self.assertDictEqual(settings_data, expected_data)

    def test_update_with_invalid_default_categories(self):
        incomes_category = self.create_category(
            transaction_type=category_constants.INCOME
        )
        expenditures_category = self.create_category(
            transaction_type=category_constants.EXPENDITURE
        )

        self.settings.default_incomes_category = incomes_category
        self.settings.default_expenditures_category = expenditures_category
        self.settings.default_account = self.account
        self.settings.save()

        data = {
            "default_incomes_category": expenditures_category.pk,
            "default_expenditures_category": incomes_category.pk,
            "default_account": self.account.pk,
            "transactions_per_page": self.settings.transactions_per_page + 10,
            "language": "en",
        }

        url = reverse("settings:update")
        response = self.client.post(url, data=data, follow=True)

        # Assert status code is correct
        self.assertEqual(response.status_code, 200)

        form = response.context.get("form")

        # Assert form is invalid
        self.assertFalse(form.is_valid())

        # Assert form errors are correct
        expected_message = _(
            "Select a valid choice. That choice is not one of the available choices."
        )
        self.assertEqual(
            form.errors,
            {
                "default_incomes_category": [expected_message],
                "default_expenditures_category": [expected_message],
            },
        )

        # Assert settings are not updated
        updated_settings = Settings.objects.get(pk=self.settings.pk)
        settings_data = {
            "pk": updated_settings.pk,
            "default_incomes_category": updated_settings.default_incomes_category,
            "default_expenditures_category": updated_settings.default_expenditures_category,
            "default_account": updated_settings.default_account,
            "transactions_per_page": updated_settings.transactions_per_page,
        }
        expected_data = {
            "pk": self.settings.pk,
            "default_incomes_category": self.settings.default_incomes_category,
            "default_expenditures_category": self.settings.default_expenditures_category,
            "default_account": self.settings.default_account,
            "transactions_per_page": self.settings.transactions_per_page,
        }
        self.assertDictEqual(settings_data, expected_data)

    def test_base_currency_choices_are_the_users_currencies(self):
        currency = self.create_currency(name="Euro", code="EUR")
        other_user = self.create_user(email="richard.roe@example.com")
        other_currency = self.create_currency(author=other_user)

        response = self.client.get(reverse("settings:update"))

        choices = response.context["form"].fields["base_currency"].queryset
        self.assertIn(currency, choices)
        self.assertNotIn(other_currency, choices)

    def test_set_base_currency(self):
        currency = self.create_currency(name="Euro", code="EUR")

        response = self.client.get(reverse("settings:update"))
        data = {
            name: value
            for name, value in response.context["form"].initial.items()
            if value is not None
        }
        data["base_currency"] = currency.pk

        response = self.client.post(reverse("settings:update"), data)

        self.assertEqual(response.status_code, 302, getattr(response, "context", None))
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.base_currency, currency)


class TaxRateSettingsTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.client.force_login(self.user)

    def post(self, **values):
        settings = self.user.settings
        data = {
            "transactions_per_page": settings.transactions_per_page,
            "language": settings.language,
            "receipt_fill_category": "on",
            "receipt_fill_tags": "on",
            **values,
        }
        return self.client.post(reverse("settings:update"), data)

    def test_rates_are_saved_and_shown(self):
        self.post(dividend_tax_rate="5", sale_tax_rate="10")

        self.user.settings.refresh_from_db()
        self.assertEqual(self.user.settings.dividend_tax_rate, Decimal("5"))
        self.assertEqual(self.user.settings.sale_tax_rate, Decimal("10"))
        response = self.client.get(reverse("settings:detail"))
        self.assertContains(response, "5%")
        self.assertContains(response, "10%")

    def test_rates_are_percentages(self):
        response = self.post(sale_tax_rate="101")

        self.assertFormError(
            response.context["form"],
            "sale_tax_rate",
            "Ensure this value is less than or equal to 100.",
        )
