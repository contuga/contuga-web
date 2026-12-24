from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.mixins import TestMixin

from ..models import CategoryRule


class CategoryRuleAPITestCase(APITestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.groceries = self.create_category(
            name="Groceries", transaction_type=EXPENDITURE
        )
        self.salary = self.create_category(name="Salary", transaction_type=INCOME)
        self.food = self.create_tag(name="food")
        token, _ = Token.objects.get_or_create(user=self.user)
        self.client = APIClient(HTTP_AUTHORIZATION="Token " + token.key)
        self.list_url = reverse("category-rule-list")

    def link(self, name, obj):
        return "http://testserver" + reverse(f"{name}-detail", args=[obj.pk])

    def rule(self, pattern, **kwargs):
        kwargs.setdefault("author", self.user)
        kwargs.setdefault("category", self.groceries)
        return CategoryRule.objects.create(pattern=pattern, **kwargs)

    def test_requires_authentication(self):
        self.assertEqual(APIClient().get(self.list_url).status_code, 403)

    def test_list_manual_first_and_only_mine(self):
        learned = self.rule("billa", source=CategoryRule.LEARNED)
        second = self.rule("lidl", priority=1)
        first = self.rule("kaufland", priority=0)
        other = self.create_user(email="richard.roe@example.com")
        self.rule("theirs", author=other, category=self.create_category(author=other))

        response = self.client.get(self.list_url)

        self.assertEqual(
            [rule["pattern"] for rule in response.json()["results"]],
            [first.pattern, second.pattern, learned.pattern],
        )

    def test_create(self):
        self.rule("first", priority=3)

        response = self.client.post(
            self.list_url,
            {
                "pattern": "Lidl",
                "match_type": CategoryRule.STARTS_WITH,
                "transaction_type": EXPENDITURE,
                "category": self.link("category", self.groceries),
                "tags": [self.link("tag", self.food)],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.content)
        rule = CategoryRule.objects.get(pattern="Lidl")
        self.assertEqual(
            (rule.author, rule.priority, rule.source, list(rule.tags.all())),
            (self.user, 4, CategoryRule.MANUAL, [self.food]),
        )
        self.assertEqual(response.json()["source"], CategoryRule.MANUAL)

    def test_create_keeps_an_explicit_priority(self):
        self.rule("first", priority=3)

        response = self.client.post(
            self.list_url,
            {
                "pattern": "Lidl",
                "match_type": CategoryRule.STARTS_WITH,
                "transaction_type": EXPENDITURE,
                "category": self.link("category", self.groceries),
                "priority": 0,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(CategoryRule.objects.get(pattern="Lidl").priority, 0)

    def test_validation(self):
        other = self.create_user(email="richard.roe@example.com")
        cases = {
            "pattern": {"pattern": "  "},
            "category": {"category": self.link("category", self.salary)},
            "amount_max": {"amount_min": "10", "amount_max": "5"},
        }
        cases["category theirs"] = {
            "category": self.link("category", self.create_category(author=other))
        }
        for case, values in cases.items():
            with self.subTest(case):
                data = {
                    "pattern": "lidl",
                    "transaction_type": EXPENDITURE,
                    "category": self.link("category", self.groceries),
                    **values,
                }
                response = self.client.post(self.list_url, data, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertIn(case.split()[0], response.json())
        self.assertFalse(CategoryRule.objects.exists())

    def test_partial_update_is_validated_against_the_rule(self):
        rule = self.rule("lidl", amount_min=10)
        url = self.link("category-rule", rule)

        response = self.client.patch(url, {"amount_max": "5"}, format="json")
        self.assertEqual(response.status_code, 400)

        response = self.client.patch(url, {"is_enabled": False}, format="json")
        self.assertEqual(response.status_code, 200)
        rule.refresh_from_db()
        self.assertFalse(rule.is_enabled)

    def test_source_and_hits_are_read_only(self):
        rule = self.rule("lidl")

        self.client.patch(
            self.link("category-rule", rule),
            {"source": CategoryRule.LEARNED, "hits": 99},
            format="json",
        )

        rule.refresh_from_db()
        self.assertEqual((rule.source, rule.hits), (CategoryRule.MANUAL, 0))

    def test_other_users_rules_are_404(self):
        other = self.create_user(email="richard.roe@example.com")
        theirs = self.rule(
            "lidl", author=other, category=self.create_category(author=other)
        )

        url = self.link("category-rule", theirs)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.delete(url).status_code, 404)

    def test_suggest(self):
        rule = self.rule("lidl", account=self.account)
        url = reverse("category-rule-suggest")
        params = {"description": "LIDL Sofia", "transaction_type": EXPENDITURE}

        response = self.client.get(url, {**params, "account": self.account.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["rule"]["url"], self.link("category-rule", rule)
        )

        response = self.client.get(url, params)
        self.assertEqual(response.json(), {"rule": None})

        response = self.client.get(url, {"description": "Lidl"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("transaction_type", response.json())

    def test_apply(self):
        self.rule("lidl").tags.add(self.food)
        transaction = self.create_transaction(description="Lidl", category=None)
        transaction.category = None
        transaction.save()
        url = reverse("category-rule-apply")

        response = self.client.post(url, {"dry_run": True}, format="json")
        expected_change = {
            "transaction": self.link("transaction", transaction),
            "rule": self.link("category-rule", CategoryRule.objects.get()),
            "category": self.link("category", self.groceries),
            "new_tags": [self.link("tag", self.food)],
        }
        self.assertEqual(
            response.json(), {"applied": False, "changes": [expected_change]}
        )
        transaction.refresh_from_db()
        self.assertIsNone(transaction.category)

        response = self.client.post(url, {}, format="json")
        self.assertEqual(response.json()["applied"], True)
        transaction.refresh_from_db()
        self.assertEqual(transaction.category, self.groceries)
        self.assertEqual(list(transaction.tags.all()), [self.food])
