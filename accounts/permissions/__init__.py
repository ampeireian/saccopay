"""Permission classes and role helpers for SaccoPay."""
from .base import IsSuperAdmin, IsSaccoAdmin, IsMember, IsSaccoAdminAny, IsChairperson
from .roles import (
    IsTreasurer,
    IsAuditor,
    CanApproveLoan,
    CanRecordSavings,
    CanRecordRepayment,
    CanResetMemberPin,
    CanManageMembers,
    CanReverseTransaction,
    CanCreateLoan,
    CanManageAnnouncements,
    CanManageSettings,
)
from .matrix import (
    ROLE_PERMISSIONS,
    has_permission_for,
    friendly_permission_error,
)

__all__ = [
    "IsSuperAdmin",
    "IsSaccoAdmin",
    "IsMember",
    "IsSaccoAdminAny",
    "IsChairperson",
    "IsTreasurer",
    "IsAuditor",
    "CanApproveLoan",
    "CanRecordSavings",
    "CanRecordRepayment",
    "CanResetMemberPin",
    "CanManageMembers",
    "CanReverseTransaction",
    "CanCreateLoan",
    "CanManageAnnouncements",
    "CanManageSettings",
    "ROLE_PERMISSIONS",
    "has_permission_for",
    "friendly_permission_error",
]