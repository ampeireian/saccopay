"""CBV mixins — role gates for Django template views."""
from __future__ import annotations

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied

from accounts.permissions.matrix import friendly_permission_error, has_permission_for


class RoleGateMixin(LoginRequiredMixin):
    """
    Base for all role-gated CBVs. Reads `permission_key` from the class.
    Denies with a specific message via PermissionDenied → 403 handler.
    """

    permission_key: str = ""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()  # LoginRequiredMixin
        if not has_permission_for(request.user.sub_role, self.permission_key):
            raise PermissionDenied(
                friendly_permission_error(request.user.sub_role, self.permission_key)
            )
        return super().dispatch(request, *args, **kwargs)


# ---------------------------------------------------------------------------
# Role-level mixins
# ---------------------------------------------------------------------------
class SuperAdminRequiredMixin(LoginRequiredMixin):
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not getattr(request.user, "is_super_admin", False):
            raise PermissionDenied("Only the platform owner can access this.")
        return super().dispatch(request, *args, **kwargs)


class SaccoAdminAnyMixin(LoginRequiredMixin):
    """Any SACCO_ADMIN (Treasurer / Chairperson / Auditor)."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not getattr(request.user, "is_sacco_admin", False):
            raise PermissionDenied("Only SACCO administrators can access this.")
        return super().dispatch(request, *args, **kwargs)


class MemberRequiredMixin(LoginRequiredMixin):
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not getattr(request.user, "is_member", False):
            raise PermissionDenied("Only members can access this page.")
        return super().dispatch(request, *args, **kwargs)


# ---------------------------------------------------------------------------
# Sub-role mixins
# ---------------------------------------------------------------------------
class TreasurerRequiredMixin(RoleGateMixin):
    permission_key = "record_savings"


class ChairpersonRequiredMixin(RoleGateMixin):
    permission_key = "approve_loan"


class ChairpersonOrTreasurerRequiredMixin(RoleGateMixin):
    permission_key = "manage_announcements"


# ---------------------------------------------------------------------------
# Action-specific mixins
# ---------------------------------------------------------------------------
class CanApproveLoanMixin(RoleGateMixin):
    permission_key = "approve_loan"


class CanRecordSavingsMixin(RoleGateMixin):
    permission_key = "record_savings"


class CanRecordRepaymentMixin(RoleGateMixin):
    permission_key = "record_repayment"


class CanResetMemberPinMixin(RoleGateMixin):
    permission_key = "reset_member_pin"


class CanManageMembersMixin(RoleGateMixin):
    permission_key = "add_member"


class CanReverseTransactionMixin(RoleGateMixin):
    permission_key = "reverse_transaction"


class CanCreateLoanMixin(RoleGateMixin):
    permission_key = "create_loan"


class CanManageAnnouncementsMixin(RoleGateMixin):
    permission_key = "manage_announcements"


class CanManageSettingsMixin(RoleGateMixin):
    permission_key = "manage_settings"


class AuditorReadOnlyMixin(RoleGateMixin):
    """Marker mixin: Auditor can *view* everything the base view allows."""

    permission_key = "view_dashboard"