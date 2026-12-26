from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from contuga.mixins import TestMixin

from ..models import Goal


class GoalViewsTestCase(TestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency(name="Euro", code="EUR")
        self.account = self.create_account(name="Savings")
        self.client.force_login(self.user)

    def create_goal(self, **kwargs):
        return Goal.objects.create(
            **{
                "author": self.user,
                "name": "Holiday",
                "account": self.account,
                "amount": Decimal("1000"),
                **kwargs,
            }
        )

    def save(self, url=None, **data):
        return self.client.post(
            url or reverse("goals:create"),
            {
                "name": "Holiday",
                "account": self.account.pk,
                "amount": "1000",
                "date": "",
                **data,
            },
        )

    def test_list(self):
        self.create_goal()
        self.create_income(amount=Decimal("250"))

        response = self.client.get(reverse("goals:list"))

        self.assertContains(response, "250.00 of 1,000.00 EUR")
        self.assertContains(response, "750.00 EUR to go")

    def test_list_without_goals(self):
        self.assertContains(self.client.get(reverse("goals:list")), "No goals yet.")

    def test_create(self):
        self.assertRedirects(self.save(), reverse("goals:list"))

        self.assertEqual(Goal.objects.get().author, self.user)

    def test_invalid_goals_are_refused(self):
        closed = self.create_account(name="Closed", is_active=False)
        other = self.create_user("richard.roe@example.com", "password")
        theirs = self.create_account(name="Theirs", owner=other)
        yesterday = timezone.localdate() - timedelta(days=1)

        for field, value in (
            ("account", closed.pk),
            ("account", theirs.pk),
            ("amount", "0"),
            ("date", yesterday.isoformat()),
        ):
            with self.subTest(field=field, value=value):
                response = self.save(**{field: value})
                self.assertIn(field, response.context["form"].errors)
        self.assertFalse(Goal.objects.exists())

    def test_an_account_has_one_goal(self):
        self.create_goal()

        self.assertEqual(
            self.save().context["form"].errors["account"],
            ["This account already has a goal."],
        )

    def test_a_goal_past_its_date_in_a_closed_account_can_be_edited(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        goal = self.create_goal(date=yesterday)
        self.account.is_active = False
        self.account.save()

        self.save(
            reverse("goals:update", args=[goal.pk]),
            name="Trip",
            date=yesterday.isoformat(),
        )

        goal.refresh_from_db()
        self.assertEqual(goal.name, "Trip")

    def test_delete_keeps_the_account(self):
        goal = self.create_goal()

        self.client.post(reverse("goals:delete", args=[goal.pk]))

        self.assertFalse(Goal.objects.exists())
        self.account.refresh_from_db()

    def test_other_users_goals_are_out_of_reach(self):
        goal = self.create_goal()
        self.client.force_login(self.create_user("richard.roe@example.com", "password"))

        self.assertNotContains(self.client.get(reverse("goals:list")), "Holiday")
        for name in ("update", "delete"):
            with self.subTest(name):
                url = reverse(f"goals:{name}", args=[goal.pk])
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_login_is_required(self):
        self.client.logout()

        self.assertEqual(self.client.get(reverse("goals:list")).status_code, 302)

    def test_dashboard_shows_goals_once_there_are_some(self):
        url = reverse("dashboard:index")
        self.assertNotContains(self.client.get(url), "dashboard-goals")

        self.create_goal()

        self.assertContains(self.client.get(url), "dashboard-goals")
