"""Prove role permissions are enforced exactly as the matrix says."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Role, SubRole, User
from accounts.permissions.matrix import (
    friendly_permission_error,
    has_permission_for,
)
from saccos.models import SACCO
from saccos.services.sacco import create_sacco_with_admin


class PermissionMatrixTests(TestCase):
    """Pure-function tests — no HTTP, no DB."""

    def test_treasurer_can_record_savings(self):
        self.assertTrue(has_permission_for(SubRole.TREASURER, "record_savings"))

    def test_chairperson_cannot_record_savings(self):
        self.assertFalse(has_permission_for(SubRole.CHAIRPERSON, "record_savings"))

    def test_auditor_cannot_record_savings(self):
        self.assertFalse(has_permission_for(SubRole.AUDITOR, "record_savings"))

    def test_chairperson_can_approve_loan(self):
        self.assertTrue(has_permission_for(SubRole.CHAIRPERSON, "approve_loan"))

    def test_treasurer_cannot_approve_loan(self):
        self.assertFalse(has_permission_for(SubRole.TREASURER, "approve_loan"))

    def test_everyone_can_view_dashboard(self):
        for sr in (SubRole.TREASURER, SubRole.CHAIRPERSON, SubRole.AUDITOR):
            self.assertTrue(has_permission_for(sr, "view_dashboard"))

    def test_friendly_message_contains_role_and_action(self):
        msg = friendly_permission_error(SubRole.AUDITOR, "record_savings")
        self.assertIn("Auditor", msg)
        self.assertIn("recording savings", msg)
        self.assertIn("Treasurer", msg)


class UserRolePropertyTests(TestCase):
    def setUp(self):
        self.res = create_sacco_with_admin(
            name="Test SACCO",
            district="Kampala",
            support_phone="+256700000000",
            subscription_expiry=date.today() + timedelta(days=30),
            chairperson_name="Chair Person",
            chairperson_phone="+256700111001",
            treasurer_name="Treasurer Person",
            treasurer_phone="+256700111002",
        )

    def test_chairperson_is_chairperson_not_treasurer(self):
        chair = self.res.chairperson
        self.assertTrue(chair.is_chairperson)
        self.assertFalse(chair.is_treasurer)
        self.assertFalse(chair.is_auditor)
        self.assertTrue(chair.is_sacco_admin)

    def test_treasurer_is_treasurer_not_chairperson(self):
        tre = self.res.treasurer
        self.assertTrue(tre.is_treasurer)
        self.assertFalse(tre.is_chairperson)
        self.assertFalse(tre.is_auditor)

    def test_username_is_derived_from_sacco_code_and_phone(self):
        chair = self.res.chairperson
        expected = f"{self.res.sacco.sacco_code}-256700111001"
        self.assertEqual(chair.username, expected)