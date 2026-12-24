from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from contuga.contrib.transactions.constants import EXPENDITURE, INCOME
from contuga.mixins import TestMixin

from ..models import CategoryRule


class CategoryRuleViewTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.groceries = self.create_category(
            name="Groceries", transaction_type=EXPENDITURE
        )
        self.client.force_login(self.user)

    def rule(self, pattern, **kwargs):
        kwargs.setdefault("author", self.user)
        kwargs.setdefault("category", self.groceries)
        return CategoryRule.objects.create(pattern=pattern, **kwargs)

    def action(self, rule, action):
        return self.client.post(
            reverse("categories:rule-action", args=[rule.pk, action])
        )

    def priorities(self):
        return list(
            CategoryRule.objects.filter(source=CategoryRule.MANUAL).values_list(
                "pattern", flat=True
            )
        )

    def test_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("categories:rules"))
        self.assertEqual(response.status_code, 302)

    def test_list_separates_learned_rules(self):
        manual = self.rule("lidl")
        learned = self.rule("billa", source=CategoryRule.LEARNED)
        other = self.create_user(email="richard.roe@example.com")
        self.rule("theirs", author=other, category=self.create_category(author=other))

        response = self.client.get(reverse("categories:rules"))

        self.assertEqual(list(response.context["rules"]), [manual])
        self.assertEqual(list(response.context["learned_rules"]), [learned])
        self.assertNotContains(response, "theirs")

    def test_try_it(self):
        rule = self.rule("lidl")
        url = reverse("categories:rules")

        response = self.client.get(
            url, {"description": "LIDL Sofia", "transaction_type": EXPENDITURE}
        )
        self.assertEqual(response.context["tried"], rule)
        self.assertContains(response, 'id="tryResult"')

        response = self.client.get(
            url, {"description": "LIDL Sofia", "transaction_type": INCOME}
        )
        self.assertIsNone(response.context["tried"])
        self.assertContains(response, "No rule matches.")

    def test_create_goes_last(self):
        self.rule("first", priority=4)
        tag = self.create_tag(name="food")

        response = self.client.post(
            reverse("categories:rule-create"),
            {
                "pattern": "Lidl",
                "match_type": CategoryRule.CONTAINS,
                "transaction_type": EXPENDITURE,
                "category": self.groceries.pk,
                "tags": [tag.pk],
                "is_enabled": "on",
            },
        )

        self.assertRedirects(response, reverse("categories:rules"))
        rule = CategoryRule.objects.get(pattern="Lidl")
        self.assertEqual(
            (rule.author, rule.priority, rule.source),
            (self.user, 5, CategoryRule.MANUAL),
        )
        self.assertEqual(list(rule.tags.all()), [tag])

    def test_create_rejects_other_users_category(self):
        other = self.create_user(email="richard.roe@example.com")
        theirs = self.create_category(author=other, transaction_type=EXPENDITURE)

        response = self.client.post(
            reverse("categories:rule-create"),
            {
                "pattern": "Lidl",
                "match_type": CategoryRule.CONTAINS,
                "transaction_type": EXPENDITURE,
                "category": theirs.pk,
            },
        )

        self.assertIn("category", response.context["form"].errors)
        self.assertFalse(CategoryRule.objects.exists())

    def test_create_is_prefilled_from_the_query(self):
        response = self.client.get(
            reverse("categories:rule-create"),
            {"pattern": "Lidl", "category": self.groceries.pk},
        )

        initial = response.context["form"].initial
        self.assertEqual(initial["pattern"], "Lidl")
        self.assertEqual(initial["category"], str(self.groceries.pk))

    def test_update(self):
        rule = self.rule("lidl")

        response = self.client.post(
            reverse("categories:rule-update", args=[rule.pk]),
            {
                "pattern": "billa",
                "match_type": CategoryRule.EQUALS,
                "transaction_type": EXPENDITURE,
                "category": self.groceries.pk,
            },
        )

        self.assertRedirects(response, reverse("categories:rules"))
        rule.refresh_from_db()
        self.assertEqual(
            (rule.pattern, rule.match_type, rule.is_enabled),
            ("billa", CategoryRule.EQUALS, False),
        )

    def test_delete(self):
        rule = self.rule("lidl")
        url = reverse("categories:rule-delete", args=[rule.pk])

        self.assertContains(self.client.get(url), "lidl")
        self.assertRedirects(self.client.post(url), reverse("categories:rules"))
        self.assertFalse(CategoryRule.objects.exists())

    def test_move(self):
        a, b, c = (self.rule(p, priority=i) for i, p in enumerate("abc"))

        self.action(c, "up")
        self.assertEqual(self.priorities(), ["a", "c", "b"])
        self.action(a, "down")
        self.assertEqual(self.priorities(), ["c", "a", "b"])
        self.action(c, "up")
        self.assertEqual(self.priorities(), ["c", "a", "b"])

    def test_toggle(self):
        rule = self.rule("lidl")

        self.assertRedirects(self.action(rule, "toggle"), reverse("categories:rules"))
        rule.refresh_from_db()
        self.assertFalse(rule.is_enabled)

    def test_keep_a_learned_rule(self):
        self.rule("first", priority=2)
        learned = self.rule("billa", source=CategoryRule.LEARNED)

        self.action(learned, "keep")

        learned.refresh_from_db()
        self.assertEqual((learned.source, learned.priority), (CategoryRule.MANUAL, 3))

    def test_other_users_rules_are_404(self):
        other = self.create_user(email="richard.roe@example.com")
        theirs = self.rule(
            "lidl", author=other, category=self.create_category(author=other)
        )

        for name in ("rule-update", "rule-delete"):
            with self.subTest(name):
                url = reverse(f"categories:{name}", args=[theirs.pk])
                self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.action(theirs, "toggle").status_code, 404)
        theirs.refresh_from_db()
        self.assertTrue(theirs.is_enabled)

    def test_in_bulgarian(self):
        rule = self.rule("lidl")
        rule.hits = 3
        rule.save()

        with translation.override("bg"):
            response = self.client.get(reverse("categories:rules"))

        self.assertContains(response, "Правила за категории")
        self.assertContains(response, "Съдържа")
        self.assertContains(response, "използвано 3 пъти")

    def test_unknown_action_and_get_are_rejected(self):
        rule = self.rule("lidl")
        url = reverse("categories:rule-action", args=[rule.pk, "toggle"])

        self.assertEqual(self.action(rule, "explode").status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 405)


class CategoryRuleSuggestViewTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.groceries = self.create_category(
            name="Groceries", transaction_type=EXPENDITURE
        )
        self.client.force_login(self.user)
        self.url = reverse("categories:rule-suggest")

    def suggest(self, **params):
        params.setdefault("transaction_type", EXPENDITURE)
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_suggests_the_category_and_tags(self):
        rule = CategoryRule.objects.create(
            author=self.user, pattern="lidl", category=self.groceries
        )
        rule.tags.add(self.create_tag(name="food"))

        self.assertEqual(
            self.suggest(description="LIDL Sofia"),
            {
                "rule": rule.pk,
                "category": str(self.groceries.pk),
                "category_name": "Groceries",
                "tags": ["food"],
            },
        )

    def test_nothing_matches(self):
        CategoryRule.objects.create(
            author=self.user, pattern="lidl", category=self.groceries
        )

        self.assertEqual(self.suggest(description="Billa"), {})
        self.assertEqual(self.suggest(description="Lidl", transaction_type=INCOME), {})
        self.assertEqual(self.suggest(description=""), {})

    def test_account_and_amount_narrow_the_rules(self):
        cash = self.create_account(name="Cash")
        CategoryRule.objects.create(
            author=self.user,
            pattern="lidl",
            category=self.groceries,
            account=self.account,
            amount_max=50,
        )

        self.assertTrue(
            self.suggest(description="Lidl", account=self.account.pk, amount="20")
        )
        self.assertEqual(
            self.suggest(description="Lidl", account=cash.pk, amount="20"), {}
        )
        self.assertEqual(
            self.suggest(description="Lidl", account=self.account.pk, amount="80"), {}
        )

    def test_another_users_account_is_not_accepted(self):
        other = self.create_user(email="richard.roe@example.com")
        theirs = self.create_account(owner=other)
        CategoryRule.objects.create(
            author=self.user, pattern="lidl", category=self.groceries
        )

        self.assertEqual(self.suggest(description="Lidl", account=theirs.pk), {})

    def test_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_rendered_on_the_transaction_forms(self):
        for name in ("transactions:create", "transactions:list"):
            with self.subTest(name):
                self.assertContains(self.client.get(reverse(name)), self.url)


class CategoryRuleApplyViewTests(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.groceries = self.create_category(
            name="Groceries", transaction_type=EXPENDITURE
        )
        self.other = self.create_category(name="Other", transaction_type=EXPENDITURE)
        CategoryRule.objects.create(
            author=self.user, pattern="lidl", category=self.groceries
        )
        self.client.force_login(self.user)
        self.url = reverse("categories:rule-apply")

    def expenditure(self, description, category=None, **kwargs):
        transaction = self.create_transaction(description=description, **kwargs)
        transaction.category = category
        transaction.save()
        return transaction

    def preview(self, **params):
        response = self.client.get(self.url, {"date_from": "", **params})
        return [change.transaction for change in response.context["changes"]]

    def test_nothing_is_planned_before_preview(self):
        self.expenditure("Lidl")

        response = self.client.get(self.url)

        self.assertIsNone(response.context.get("changes"))

    def test_only_uncategorised_by_default(self):
        uncategorised = self.expenditure("Lidl")
        self.expenditure("Lidl Sofia", category=self.other)
        self.expenditure("Billa")

        self.assertEqual(self.preview(), [uncategorised])
        self.assertEqual(len(self.preview(replace="on")), 2)

    def test_date_range(self):
        self.expenditure("Lidl", date="2026-01-31")
        february = self.expenditure("Lidl", date="2026-02-01")
        self.expenditure("Lidl", date="2026-03-01")

        self.assertEqual(
            self.preview(date_from="2026-02-01", date_to="2026-02-28"), [february]
        )

    def test_transfers_are_left_alone(self):
        other_account = self.create_account(name="Savings")
        self.client.post(
            reverse("transactions:internal_transfer_form"),
            {
                "from_account": self.account.pk,
                "to_account": other_account.pk,
                "amount": "10",
                "description": "Lidl",
                "date": "2026-12-01",
            },
        )
        self.assertEqual(self.user.transactions.count(), 2)

        self.assertEqual(self.preview(replace="on"), [])

    def test_apply_changes_only_what_was_shown(self):
        shown = self.expenditure("Lidl")
        later = self.expenditure("Lidl Sofia")

        response = self.client.post(
            self.url, {"date_from": "", "transactions": [shown.pk]}, follow=True
        )

        self.assertRedirects(response, reverse("categories:rules"))
        self.assertContains(response, "1 transaction was categorised.")
        shown.refresh_from_db()
        later.refresh_from_db()
        self.assertEqual(shown.category, self.groceries)
        self.assertIsNone(later.category)

    def test_invalid_form_changes_nothing(self):
        shown = self.expenditure("Lidl")

        response = self.client.post(
            self.url, {"date_from": "not a date", "transactions": [shown.pk]}
        )

        self.assertRedirects(response, self.url)
        shown.refresh_from_db()
        self.assertIsNone(shown.category)

    def test_other_users_transactions_are_not_changed(self):
        other = self.create_user(email="richard.roe@example.com")
        theirs = self.expenditure(
            "Lidl", author=other, account=self.create_account(owner=other)
        )

        self.client.post(self.url, {"date_from": "", "transactions": [theirs.pk]})

        theirs.refresh_from_db()
        self.assertIsNone(theirs.category)
