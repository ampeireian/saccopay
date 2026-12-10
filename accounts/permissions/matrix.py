"""Permission matrix — one place to declare who can do what."""
from __future__ import annotations

from accounts.models import SubRole


# Keys are the *permission keys* used throughout views.
# Values are the set of sub-roles allowed to perform the action.
#
# Per spec (Section 5):
#   Treasurer     — full write
#   Chairperson   — read everything + approve/reject loans + manage announcements
#   Auditor       — read everything only
ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    # Read operations — every SACCO admin can read everything.
    "view_dashboard": frozenset({SubRole.TREASURER, SubRole.CHAIRPERSON, SubRole.AUDITOR}),
    "view_members": frozenset({SubRole.TREASURER, SubRole.CHAIRPERSON, SubRole.AUDITOR}),
    "view_savings": frozenset({SubRole.TREASURER, SubRole.CHAIRPERSON, SubRole.AUDITOR}),
    "view_loans": frozenset({SubRole.TREASURER, SubRole.CHAIRPERSON, SubRole.AUDITOR}),
    "view_analytics": frozenset({SubRole.TREASURER, SubRole.CHAIRPERSON, SubRole.AUDITOR}),
    "view_audit_log": frozenset({SubRole.TREASURER, SubRole.CHAIRPERSON, SubRole.AUDITOR}),
    "export_reports": frozenset({SubRole.TREASURER, SubRole.CHAIRPERSON, SubRole.AUDITOR}),

    # Writes
    "add_member": frozenset({SubRole.TREASURER}),
    "reset_member_pin": frozenset({SubRole.TREASURER}),
    "record_savings": frozenset({SubRole.TREASURER}),
    "reverse_transaction": frozenset({SubRole.TREASURER}),
    "create_loan": frozenset({SubRole.TREASURER}),
    "approve_loan": frozenset({SubRole.CHAIRPERSON}),
    "reject_loan": frozenset({SubRole.CHAIRPERSON}),
    "record_repayment": frozenset({SubRole.TREASURER}),
    "reverse_repayment": frozenset({SubRole.TREASURER}),
    "manage_announcements": frozenset({SubRole.TREASURER, SubRole.CHAIRPERSON}),
    "manage_settings": frozenset({SubRole.TREASURER}),
}


# Human-friendly labels used in error messages.
PERMISSION_LABELS: dict[str, str] = {
    "add_member": "adding members",
    "reset_member_pin": "resetting member PINs",
    "record_savings": "recording savings",
    "reverse_transaction": "reversing transactions",
    "create_loan": "creating loans",
    "approve_loan": "approving loans",
    "reject_loan": "rejecting loans",
    "record_repayment": "recording loan repayments",
    "reverse_repayment": "reversing repayments",
    "manage_announcements": "managing announcements",
    "manage_settings": "managing settings",
}


# Verdicts are cached per (sub_role, permission) so a single request never
# calls this more than a handful of times.
_cache: dict[tuple[str, str], bool] = {}


def has_permission_for(sub_role: str, permission_key: str) -> bool:
    """
    Return True if the given sub_role is allowed to perform permission_key.
    Unknown permission keys default to False (deny) — safer for new features.
    """
    key = (sub_role or "", permission_key)
    cached = _cache.get(key)
    if cached is not None:
        return cached
    allowed = permission_key in ROLE_PERMISSIONS and sub_role in ROLE_PERMISSIONS[permission_key]
    _cache[key] = allowed
    return allowed


def friendly_permission_error(sub_role: str, permission_key: str) -> str:
    """
    Compose the exact message the user sees on a 403.
    E.g. 'Your role (Auditor) does not allow recording savings. Ask your Treasurer.'
    """
    from accounts.models import SubRole as SR

    label = PERMISSION_LABELS.get(permission_key, permission_key.replace("_", " "))
    role_label = {
        SR.TREASURER: "Treasurer",
        SR.CHAIRPERSON: "Chairperson",
        SR.AUDITOR: "Auditor",
    }.get(sub_role, sub_role or "Unknown role")

    who_helps = {
        "record_savings": "Ask your Treasurer.",
        "reverse_transaction": "Ask your Treasurer.",
        "record_repayment": "Ask your Treasurer.",
        "reverse_repayment": "Ask your Treasurer.",
        "add_member": "Ask your Treasurer.",
        "reset_member_pin": "Ask your Treasurer.",
        "create_loan": "Ask your Treasurer.",
        "approve_loan": "Ask your Chairperson.",
        "reject_loan": "Ask your Chairperson.",
        "manage_announcements": "Ask your Chairperson or Treasurer.",
        "manage_settings": "Ask your Treasurer.",
    }.get(permission_key, "")

    base = f"Your role ({role_label}) does not allow {label}."
    return f"{base} {who_helps}".strip()