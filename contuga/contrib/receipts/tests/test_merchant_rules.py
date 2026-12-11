from django.test import TestCase
from django.urls import reverse

from contuga.contrib.categories.constants import EXPENDITURE, INCOME
from contuga.contrib.categories.models import CategoryRule
from contuga.mixins import TestMixin

from ..merchant_rules import learned_category, normalize_merchant, remember_category


class MerchantRuleTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.food = self.create_category(name="Food", transaction_type=EXPENDITURE)
        self.home = self.create_category(name="Home", transaction_type=EXPENDITURE)

    def test_normalize_merchant(self):
        self.assertEqual(normalize_merchant("  LIDL   Sofia "), "lidl sofia")
        self.assertEqual(normalize_merchant(None), "")
        self.assertEqual(len(normalize_merchant("x" * 300)), 100)

    def test_remember_and_update(self):
        remember_category(self.user, "Lidl", self.food)
        self.assertEqual(learned_category(self.user, "LIDL"), self.food)

        remember_category(self.user, " lidl ", self.home)
        self.assertEqual(learned_category(self.user, "Lidl"), self.home)
        self.assertEqual(CategoryRule.objects.count(), 1)

    def test_blank_merchant_or_category_is_ignored(self):
        remember_category(self.user, "  ", self.food)
        remember_category(self.user, "Lidl", None)
        self.assertFalse(CategoryRule.objects.exists())
        self.assertIsNone(learned_category(self.user, ""))

    def test_other_users_category_is_ignored(self):
        other = self.create_user(email="other@example.com")
        theirs = self.create_category(author=other, transaction_type=EXPENDITURE)
        remember_category(self.user, "Lidl", theirs)
        self.assertFalse(CategoryRule.objects.exists())

    def test_a_manual_rule_wins_over_a_learned_one(self):
        remember_category(self.user, "Lidl Sofia", self.food)
        CategoryRule.objects.create(
            author=self.user, pattern="lidl", category=self.home
        )

        self.assertEqual(learned_category(self.user, "Lidl Sofia"), self.home)

    def test_rules_are_per_user(self):
        other = self.create_user(email="other@example.com")
        remember_category(self.user, "Lidl", self.food)
        self.assertIsNone(learned_category(other, "Lidl"))


class LearnOnSaveTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.food = self.create_category(name="Food", transaction_type=EXPENDITURE)
        self.client.force_login(self.user)

    def post(self, url, **extra):
        data = {
            "type": EXPENDITURE,
            "amount": "12.34",
            "category": self.food.pk,
            "account": self.account.pk,
            "description": "Groceries",
            **extra,
        }
        response = self.client.post(url, data=data)
        self.assertEqual(response.status_code, 302)

    def test_create_learns_the_category(self):
        self.post(reverse("transactions:create"), receipt_merchant="Lidl")
        rule = CategoryRule.objects.get()
        self.assertEqual(
            (rule.author, rule.pattern, rule.category, rule.source, rule.match_type),
            (self.user, "lidl", self.food, CategoryRule.LEARNED, CategoryRule.EQUALS),
        )

    def test_update_relearns_the_category(self):
        self.post(reverse("transactions:create"), receipt_merchant="Lidl")
        home = self.create_category(name="Home", transaction_type=EXPENDITURE)
        transaction = self.user.transactions.get()
        self.post(
            reverse("transactions:update", kwargs={"pk": transaction.pk}),
            category=home.pk,
            receipt_merchant="Lidl",
        )
        self.assertEqual(CategoryRule.objects.get().category, home)

    def test_without_merchant_nothing_is_learned(self):
        self.post(reverse("transactions:create"))
        self.assertFalse(CategoryRule.objects.exists())

    def test_income_is_not_learned(self):
        salary = self.create_category(name="Salary", transaction_type=INCOME)
        self.post(
            reverse("transactions:create"),
            type=INCOME,
            category=salary.pk,
            receipt_merchant="Lidl",
        )
        self.assertFalse(CategoryRule.objects.exists())
