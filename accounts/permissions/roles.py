"""Concrete DRF permission classes for specific actions."""
from __future__ import annotations

from rest_framework.permissions import BasePermission

from .matrix import friendly_permission_error, has_permission_for


class _SubRoleGate(BasePermission):
    """
    Base: check `request.user` is a SACCO_ADMIN with the given permission_key.
    Sets `message` dynamically so DRF returns a role-aware 403 body.
    """

    permission_key: str = ""

    def has_permission(self, request, view):
        u = getattr(request, "user", None)
        if not (u and u.is_authenticated and getattr(u, "is_sacco_admin", False)):
            self.message = "Only SACCO administrators can access this."
            return False
        if not has_permission_for(u.sub_role, self.permission_key):
            self.message = friendly_permission_error(u.sub_role, self.permission_key)
            return False
        return True


class IsTreasurer(_SubRoleGate):
    permission_key = "record_savings"
    message = "Only the Treasurer can do this."


class IsAuditor(_SubRoleGate):
    permission_key = "view_audit_log"
    message = "Only the Auditor can do this."


class CanApproveLoan(_SubRoleGate):
    permission_key = "approve_loan"


class CanRecordSavings(_SubRoleGate):
    permission_key = "record_savings"


class CanRecordRepayment(_SubRoleGate):
    permission_key = "record_repayment"


class CanResetMemberPin(_SubRoleGate):
    permission_key = "reset_member_pin"


class CanManageMembers(_SubRoleGate):
    permission_key = "add_member"


class CanReverseTransaction(_SubRoleGate):
    permission_key = "reverse_transaction"


class CanCreateLoan(_SubRoleGate):
    permission_key = "create_loan"


class CanManageAnnouncements(_SubRoleGate):
    permission_key = "manage_announcements"


class CanManageSettings(_SubRoleGate):
    permission_key = "manage_settings"