from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.contrib.transactions.models import Transaction
from contuga.mixins import TestMixin

from .. import constants, rules
from ..models import CategoryRule, normalize_text


class CategoryRuleTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.groceries = self.create_category(
            name="Groceries", transaction_type=EXPENDITURE
        )
        self.salary = self.create_category(name="Salary", transaction_type=INCOME)
        self.misc = self.create_category(name="Misc", transaction_type=constants.ALL)

    def rule(self, pattern, category=None, **kwargs):
        rule = CategoryRule(
            author=kwargs.pop("author", self.user),
            pattern=pattern,
            category=category or self.groceries,
            **kwargs,
        )
        rule.full_clean()
        rule.save()
        return rule

    def match(self, description, transaction_type=EXPENDITURE, **kwargs):
        return rules.match(self.user, description, transaction_type, **kwargs)

    def test_normalize_text(self):
        self.assertEqual(normalize_text("  LIDL   Sofia "), "lidl sofia")
        self.assertEqual(normalize_text("ЛИДЛ"), "лидл")
        self.assertEqual(normalize_text(None), "")

    def test_str_and_url(self):
        rule = self.rule("Lidl", match_type=CategoryRule.STARTS_WITH)

        self.assertEqual(str(rule), "Starts with 'Lidl' → Groceries")
        self.assertEqual(rule.get_absolute_url(), reverse("categories:rules"))

    def test_match_types(self):
        contains = self.rule("lidl")
        starts = self.rule("netflix", match_type=CategoryRule.STARTS_WITH)
        equals = self.rule("Ozone", match_type=CategoryRule.EQUALS)
        cases = {
            "Card payment LIDL Sofia": contains,
            "NETFLIX.COM 12/2026": starts,
            "Payment to Netflix": None,
            "ozone": equals,
            "Ozone.bg order": None,
            "": None,
        }

        for description, expected in cases.items():
            with self.subTest(description):
                self.assertEqual(self.match(description), expected)

    def test_cyrillic(self):
        rule = self.rule("Билла")

        self.assertEqual(self.match("ПЛАЩАНЕ БИЛЛА СОФИЯ"), rule)

    def test_transaction_type(self):
        income_rule = self.rule(
            "employer", category=self.salary, transaction_type=INCOME
        )
        any_rule = self.rule(
            "refund", category=self.misc, transaction_type=constants.ALL
        )

        self.assertEqual(self.match("Employer Ltd", INCOME), income_rule)
        self.assertIsNone(self.match("Employer Ltd", EXPENDITURE))
        self.assertEqual(self.match("Refund", INCOME), any_rule)
        self.assertEqual(self.match("Refund", EXPENDITURE), any_rule)

    def test_account_and_amount_limits(self):
        currency = self.create_currency()
        card = self.create_account(name="Card", currency=currency)
        cash = self.create_account(name="Cash", currency=currency)
        rule = self.rule(
            "shop", account=card, amount_min=Decimal("10"), amount_max=Decimal("50")
        )

        self.assertEqual(self.match("Shop", account=card, amount=Decimal("10")), rule)
        self.assertEqual(self.match("Shop", account=card, amount=Decimal("50")), rule)
        self.assertIsNone(self.match("Shop", account=cash, amount=Decimal("20")))
        self.assertIsNone(self.match("Shop", account=card, amount=Decimal("9.99")))
        self.assertIsNone(self.match("Shop", account=card, amount=Decimal("50.01")))
        self.assertIsNone(self.match("Shop"))

    def test_priority_disabled_and_learned_order(self):
        learned = self.rule("lidl", category=self.misc, source=CategoryRule.LEARNED)
        later = self.rule("lidl", priority=2)
        first = self.rule("lidl", priority=1)
        self.rule("lidl", priority=0, is_enabled=False)

        self.assertEqual(self.match("Lidl"), first)
        first.delete()
        self.assertEqual(self.match("Lidl"), later)
        later.delete()
        self.assertEqual(self.match("Lidl"), learned)

    def test_only_the_users_rules(self):
        other_user = self.create_user(email="richard.roe@example.com")
        other_category = self.create_category(name="Theirs", author=other_user)
        self.rule("lidl", category=other_category, author=other_user)

        self.assertIsNone(self.match("Lidl"))

    def test_one_query_for_many_matches(self):
        for index in range(20):
            self.rule(f"shop {index}")

        with self.assertNumQueries(2):
            rule_set = rules.RuleSet(self.user)
            matched = [
                rule_set.match(f"Shop {index} Sofia", EXPENDITURE)
                for index in range(20)
            ]

        self.assertTrue(all(matched))

    def test_validation(self):
        cases = {
            "pattern": {"pattern": "   "},
            "amount_max": {
                "pattern": "x",
                "amount_min": Decimal("10"),
                "amount_max": Decimal("5"),
            },
            "category": {
                "pattern": "x",
                "category": self.salary,
                "transaction_type": EXPENDITURE,
            },
        }
        cases["category any"] = {
            "pattern": "x",
            "category": self.groceries,
            "transaction_type": constants.ALL,
        }

        for case, values in cases.items():
            with self.subTest(case):
                with self.assertRaises(ValidationError) as error:
                    self.rule(**values)
                self.assertIn(case.split()[0], error.exception.message_dict)

    def test_record_hits(self):
        rule = self.rule("lidl")

        rules.record_hits([rule, rule])

        rule.refresh_from_db()
        self.assertEqual(rule.hits, 2)
        self.assertIsNotNone(rule.last_matched_at)


class ApplyRulesTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.groceries = self.create_category(
            name="Groceries", transaction_type=EXPENDITURE
        )
        self.other = self.create_category(name="Other", transaction_type=EXPENDITURE)
        self.food = self.create_tag(name="food")
        self.rule = CategoryRule.objects.create(
            author=self.user, pattern="lidl", category=self.groceries
        )
        self.rule.tags.add(self.food)

    def expenditure(self, description, category=None, tags=()):
        transaction = self.create_transaction(
            description=description, category=category or self.other
        )
        transaction.tags.set(tags)
        return transaction

    def test_plan_and_apply(self):
        wrong = self.expenditure("LIDL Sofia")
        missing_tag = self.expenditure("Lidl", category=self.groceries)
        done = self.expenditure("Lidl Varna", category=self.groceries, tags=[self.food])
        unmatched = self.expenditure("Billa")
        transactions = (
            Transaction.objects.filter(author=self.user)
            .select_related("account")
            .prefetch_related("tags")
        )

        changes = rules.plan(self.user, transactions)

        self.assertCountEqual(
            [change.transaction for change in changes], [wrong, missing_tag]
        )
        self.assertTrue(all(change.new_tags == [self.food] for change in changes))

        rules.apply(changes)

        for transaction in (wrong, missing_tag, done):
            transaction.refresh_from_db()
            self.assertEqual(transaction.category, self.groceries)
            self.assertEqual(list(transaction.tags.all()), [self.food])
        unmatched.refresh_from_db()
        self.assertEqual(unmatched.category, self.other)
        self.rule.refresh_from_db()
        self.assertEqual(self.rule.hits, 2)
        self.assertEqual(rules.plan(self.user, transactions.all()), [])
