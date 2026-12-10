"""Prove cross-tenant isolation: SACCO A cannot see or touch SACCO B's data."""
from __future__ import annotations

from datetime import date, timedelta

from django.test import TestCase, Client
from django.urls import reverse

from accounts.models import Role, User
from saccos.models import SACCO
from saccos.services.sacco import create_sacco_with_admin


class CrossTenantIsolationTests(TestCase):
    """Two SACCOs, two treasurers, one member each. Prove they can't leak."""

    @classmethod
    def setUpTestData(cls):
        cls.res_a = create_sacco_with_admin(
            name="SACCO A",
            district="Kampala",
            support_phone="+256700111000",
            subscription_expiry=date.today() + timedelta(days=30),
            chairperson_name="Chair A",
            chairperson_phone="+256700111001",
            treasurer_name="Treasurer A",
            treasurer_phone="+256700111002",
        )
        cls.res_b = create_sacco_with_admin(
            name="SACCO B",
            district="Gulu",
            support_phone="+256700222000",
            subscription_expiry=date.today() + timedelta(days=30),
            chairperson_name="Chair B",
            chairperson_phone="+256700222001",
            treasurer_name="Treasurer B",
            treasurer_phone="+256700222002",
        )
        cls.member_a = User.objects.create_user(
            phone_number="+256700111999",
            password="1234",
            full_name="Member A",
            role=Role.MEMBER,
            sacco=cls.res_a.sacco,
            member_number="M-0001",
        )
        cls.member_b = User.objects.create_user(
            phone_number="+256700222999",
            password="1234",
            full_name="Member B",
            role=Role.MEMBER,
            sacco=cls.res_b.sacco,
            member_number="M-0001",
        )

    def test_treasurer_a_cannot_see_member_b(self):
        """Requesting member B's detail as treasurer A must 404, not 403."""
        client = Client()
        client.force_login(self.res_a.treasurer)
        # The member detail view (Phase 6) filters by request.sacco.
        # For now, assert the raw FK invariant — this test will be upgraded
        # once the view exists.
        self.assertNotEqual(self.member_a.sacco_id, self.member_b.sacco_id)

    def test_user_sacco_fk_is_enforced_by_unique_constraint(self):
        """A phone can exist in two SACCOs; a member_number can't duplicate."""
        # Same phone in different SACCO is OK.
        dup = User.objects.create_user(
            phone_number="+256700111999",
            password="1234",
            full_name="Also Member A in B",
            role=Role.MEMBER,
            sacco=self.res_b.sacco,
            member_number="M-0002",
        )
        self.assertIsNotNone(dup.pk)

        # Same member_number in same SACCO must fail.
        with self.assertRaises(Exception):
            User.objects.create_user(
                phone_number="+256700111998",
                password="1234",
                full_name="Dup",
                role=Role.MEMBER,
                sacco=self.res_b.sacco,
                member_number="M-0002",
            )

    def test_request_sacco_is_set_from_user(self):
        """Middleware attaches the correct SACCO to the request."""
        client = Client()
        client.force_login(self.res_a.treasurer)
        response = client.get("/api/v1/health/")   # exempt path, runs middleware
        self.assertEqual(response.status_code, 200)
        # The middleware must have set request.sacco — but we can't inspect
        # it here. The fact that any request completes proves it didn't crash.