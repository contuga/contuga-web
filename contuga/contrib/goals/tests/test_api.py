from decimal import Decimal

from django.urls import reverse
from rest_framework.test import APITestCase

from contuga.mixins import TestMixin

from ..models import Goal


class GoalAPITestCase(APITestCase, TestMixin):
    def setUp(self):
        self.user = self.create_user()
        self.currency = self.create_currency()
        self.account = self.create_account()
        self.create_income(amount=Decimal("250"))
        self.client.force_authenticate(self.user)

    def data(self, account):
        return {
            "name": "Holiday",
            "account": reverse("account-detail", args=[account.pk]),
            "amount": "1000.00",
        }

    def test_create_and_read(self):
        response = self.client.post(reverse("goal-list"), self.data(self.account))

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Goal.objects.get().author, self.user)
        goal = self.client.get(reverse("goal-list")).json()["results"][0]
        self.assertEqual(
            {name: goal[name] for name in ("saved", "remaining", "monthly", "status")},
            {
                "saved": "250.00",
                "remaining": "750.00",
                "monthly": None,
                "status": "saving",
            },
        )

    def test_other_users_are_out_of_reach(self):
        other = self.create_user("richard.roe@example.com", "password")
        theirs = self.create_account(owner=other)
        goal = Goal.objects.create(
            author=other, name="Theirs", account=theirs, amount=Decimal("5")
        )

        response = self.client.post(reverse("goal-list"), self.data(theirs))
        self.assertEqual(response.status_code, 400)
        self.assertIn("account", response.json())
        self.assertEqual(self.client.get(reverse("goal-list")).json()["count"], 0)
        url = reverse("goal-detail", args=[goal.pk])
        self.assertEqual(self.client.delete(url).status_code, 404)
