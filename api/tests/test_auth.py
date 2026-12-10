"""API auth + isolation tests."""
from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import Role, User
from ledger.services.transaction import post_transaction
from saccos.services.license import force_lock
from saccos.services.sacco import create_sacco_with_admin


class ApiAuthTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.res = create_sacco_with_admin(
            name="API Test SACCO",
            district="Kampala",
            support_phone="+256700111000",
            subscription_expiry=date.today() + timedelta(days=30),
            chairperson_name="Chair Person",
            chairperson_phone="+256700111001",
            treasurer_name="Treasurer Person",
            treasurer_phone="+256700111002",
        )
        cls.member = User.objects.create_user(
            phone_number="+256700111999",
            password="1234",
            full_name="Mary Member",
            role=Role.MEMBER,
            sacco=cls.res.sacco,
            member_number="M-0001",
        )
        cls.member.must_change_password = False
        cls.member.save(update_fields=["must_change_password"])

    def _login(self):
        client = APIClient()
        resp = client.post("/api/v1/login/", {
            "sacco_code": self.res.sacco.sacco_code,
            "phone_number": self.member.phone_number,
            "pin": "1234",
        }, format="json")
        return client, resp

    @staticmethod
    def _body(resp):
        """Return the parsed JSON body regardless of whether it's DRF or Django."""
        if hasattr(resp, "data"):
            return resp.data
        return json.loads(resp.content or b"{}")

    def test_login_success_returns_tokens(self):
        client, resp = self._login()
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn("access", resp.data)
        self.assertIn("refresh", resp.data)
        self.assertEqual(resp.data["user"]["member_number"], "M-0001")
        self.assertFalse(resp.data["must_change_password"])

    def test_login_wrong_pin_returns_400(self):
        client = APIClient()
        resp = client.post("/api/v1/login/", {
            "sacco_code": self.res.sacco.sacco_code,
            "phone_number": self.member.phone_number,
            "pin": "9999",
        }, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Invalid PIN", str(resp.data))

    def test_me_endpoint_requires_auth(self):
        client = APIClient()
        resp = client.get("/api/v1/me/")
        self.assertEqual(resp.status_code, 401)

    def test_me_endpoint_returns_profile(self):
        client, resp = self._login()
        token = resp.data["access"]
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        resp2 = client.get("/api/v1/me/")
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.data["member_number"], "M-0001")
        self.assertEqual(resp2.data["sacco_code"], self.res.sacco.sacco_code)

    def test_transactions_scoped_to_member(self):
        post_transaction(
            sacco=self.res.sacco,
            member=self.member,
            type_="SAVINGS_DEPOSIT",
            amount=Decimal("50000"),
            recorded_by=self.res.treasurer,
        )
        client, resp = self._login()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        resp2 = client.get("/api/v1/me/transactions/")
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.data["count"], 1)
        self.assertEqual(Decimal(resp2.data["results"][0]["amount"]), Decimal("50000.00"))

    def test_api_returns_403_when_sacco_locked(self):
        client, resp = self._login()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        force_lock(sacco=self.res.sacco)
        resp2 = client.get("/api/v1/me/")
        self.assertEqual(resp2.status_code, 403)
        body = self._body(resp2)
        self.assertEqual(
            body.get("detail"),
            "SACCO license expired. Contact your SACCO.",
        )

    def test_member_cannot_see_other_members_balances_in_rankings(self):
        other = User.objects.create_user(
            phone_number="+256700111888",
            password="1234",
            full_name="Other Member",
            role=Role.MEMBER,
            sacco=self.res.sacco,
            member_number="M-0002",
            must_change_password=False,
        )
        post_transaction(
            sacco=self.res.sacco, member=other,
            type_="SAVINGS_DEPOSIT", amount=Decimal("100000"),
            recorded_by=self.res.treasurer,
        )
        client, resp = self._login()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        resp2 = client.get("/api/v1/analytics/rankings/")
        self.assertEqual(resp2.status_code, 200)
        other_row = next(
            (r for r in resp2.data["rows"] if r["name"] == "Other Member"), None
        )
        self.assertIsNotNone(other_row)
        self.assertIsNone(other_row["balance"])